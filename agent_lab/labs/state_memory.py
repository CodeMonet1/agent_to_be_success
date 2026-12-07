import os
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal, TypedDict
from uuid import uuid4

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from agent_lab.labs.async_read import trace


class CheckpointInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "pause", "resume", "isolate"] = "compare"
    thread_id: str = Field("", pattern="^(?:[0-9a-f]{32})?$")


class ReportState(TypedDict, total=False):
    question: str
    draft: str
    status: str


def prepare(_state: ReportState) -> dict:
    return {"draft": "资料版本和原文段落需要记录。[SRC-01]", "status": "waiting"}


def wait_for_review(state: ReportState) -> dict:
    decision = interrupt({"draft": state["draft"]})
    return {"status": "approved" if decision == "approve" else "rejected"}


def build_review(checkpointer):
    graph = StateGraph(ReportState)
    graph.add_node(prepare)
    graph.add_node(wait_for_review)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "wait_for_review")
    graph.add_edge("wait_for_review", END)
    return graph.compile(checkpointer=checkpointer)


@asynccontextmanager
async def open_checkpoint(path: Path):
    postgres_url = os.getenv("LAB_CHECKPOINT_URL")
    if postgres_url:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(postgres_url) as saver:
            await saver.setup()
            yield saver
    else:
        async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
            yield saver


async def run_checkpoint(params: CheckpointInput, _model, *, db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    thread_id = params.thread_id if params.scenario == "resume" else uuid4().hex
    config = {"configurable": {"thread_id": thread_id}}
    before = {}
    if params.scenario != "resume":
        async with open_checkpoint(db_path) as saver:
            graph = build_review(saver)
            await graph.ainvoke({"question": "如何追溯引用？"}, config)
            before = (await graph.aget_state(config)).values
        yield trace("已写入待处理快照", f"thread_id {thread_id}")
    cases = []
    if params.scenario == "pause":
        after = before
        title = "已保存待恢复快照"
    else:
        lookup = {"configurable": {"thread_id": uuid4().hex}} if params.scenario == "isolate" else config
        async with open_checkpoint(db_path) as saver:
            graph = build_review(saver)
            snapshot = await graph.aget_state(lookup)
            if snapshot.next:
                # Resume carries only a decision; the new graph process loads the draft.
                after = await graph.ainvoke(Command(resume="approve"), lookup)
                title = "已恢复并完成"
            else:
                after = snapshot.values
                title = "没有待恢复任务"
        yield trace("重新读取检查点快照", f"状态 {after.get('status', '未找到')}", "normal" if snapshot.next else "warning")
    if before:
        cases.append({"label": "写入后", "metrics": {"状态": before["status"]}, "output": before["draft"]})
    cases.append({"label": "当前快照", "metrics": {"thread_id": thread_id or "未提供",
                                               "状态": after.get("status", "未找到")}, "output": after.get("draft", "")})
    successful = after.get("status") in ("approved", "waiting") and title != "没有待恢复任务"
    yield {"type": "result", "title": title, "status": "completed" if successful else "failed", "cases": cases,
           "note": "复制 thread_id 可在重启服务后恢复暂停的演示任务。教学审批在后续课程加入身份、版本和幂等。"}


class MemoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "conflict", "delete"] = "compare"


def memory_cycle(path: Path, scenario: str) -> tuple[dict, str | None, str | None, bool]:
    path.parent.mkdir(parents=True, exist_ok=True)
    owner = f"owner-{uuid4().hex}"
    other = f"other-{uuid4().hex}"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS preferences (
                owner TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, revision INTEGER NOT NULL,
                PRIMARY KEY (owner, name)
            )
        """)
        connection.execute("INSERT INTO preferences VALUES (?, 'format', '简洁段落', 1)", (owner,))

    with closing(sqlite3.connect(path)) as connection, connection:
        before = connection.execute(
            "SELECT value, revision FROM preferences WHERE owner=? AND name='format'", (owner,)
        ).fetchone()
        accepted = connection.execute(
            "UPDATE preferences SET value='引用表格', revision=revision+1 WHERE owner=? AND name='format' AND revision=?",
            (owner, 0 if scenario == "conflict" else before[1]),
        ).rowcount == 1
        if scenario == "delete":
            connection.execute("DELETE FROM preferences WHERE owner=? AND name='format'", (owner,))
        after = connection.execute("SELECT value FROM preferences WHERE owner=? AND name='format'",
                                   (owner,)).fetchone()
        cross = connection.execute("SELECT value FROM preferences WHERE owner=? AND name='format'",
                                   (other,)).fetchone()
        connection.execute("DELETE FROM preferences WHERE owner=?", (owner,))
    return {"偏好": before[0], "版本": before[1]}, after[0] if after else None, cross[0] if cross else None, accepted


async def run_memory(params: MemoryInput, _model, *, db_path: Path):
    before, after, cross, accepted = await run_in_threadpool(memory_cycle, db_path, params.scenario)
    yield trace("任务 A 写入记忆", "偏好使用「简洁段落」")
    yield trace("任务 B 更新与读取", after or "记忆已删除", "normal" if accepted else "warning")
    yield trace("跨用户读取", cross or "没有找到该偏好")
    if params.scenario == "conflict" and not accepted:
        yield trace("写入版本冲突", "旧版本更新被拒绝，保留当前偏好", "warning")
    cases = [
        {"label": "首次读取", "metrics": before},
        {"label": "跨任务读取", "metrics": {"偏好": after or "已删除", "更新接受": "是" if accepted else "否"}},
        {"label": "另一用户", "metrics": {"偏好": cross or "未找到"}},
    ]
    yield {"type": "result", "title": "持久记忆对照", "status": "completed" if accepted else "failed",
           "cases": cases, "note": "通过独立数据库连接验证读写。用户命名空间用于教学隔离，演示数据在运行结束后清理。"}
