import asyncio
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from time import perf_counter
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from agent_lab.labs.async_read import trace
from agent_lab.reports import Decision, DraftEdit, ReportBook, ReportError, ResearchRequest


class OpsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "failure"] = "compare"


@dataclass(frozen=True)
class RedisService:
    url: str
    name: str = "Redis"


def redis_service() -> RedisService | None:
    url = os.getenv("LAB_REDIS_URL")
    return RedisService(url) if url and find_spec("redis") else None


def redis_check(service: RedisService, state: str) -> dict:
    from redis import Redis

    namespace = f"agent-lab:{uuid4().hex}"
    stream = f"{namespace}:events"
    limit = f"{namespace}:limit"
    with Redis.from_url(service.url, socket_connect_timeout=5, socket_timeout=5, decode_responses=True) as client:
        with client.pipeline(transaction=True) as transaction:
            transaction.xadd(stream, {"state": "queued"})
            transaction.xadd(stream, {"state": state})
            transaction.expire(stream, 60)
            transaction.execute()
        events = client.xrange(stream)
        counts = []
        for _ in range(3):
            with client.pipeline(transaction=True) as transaction:
                transaction.incr(limit)
                transaction.expire(limit, 60)
                count, _ = transaction.execute()
                counts.append(count)
    return {"事件数": len(events), "最后事件": events[-1][1]["state"], "三次请求中放行": sum(count <= 2 for count in counts)}


def seed(book: ReportBook) -> tuple[str, dict]:
    owner = book.identity(book.session())
    return owner, book.start(owner, ResearchRequest(question="如何保留引用？", sources=["引用规范.md"],
                                                    request_id=uuid4().hex))


def access_check(path: Path, denied: bool) -> tuple[int, int]:
    book = ReportBook(path)
    owner, report = seed(book)
    actor = book.identity(book.session()) if denied else owner
    first = 200
    try:
        book.read(actor, report["id"])
    except ReportError as error:
        first = error.status
    other = book.identity(book.session())
    try:
        book.read(other, report["id"])
    except ReportError as error:
        return first, error.status
    return first, 200


async def run_access(params: OpsInput, _model, *, db_path: Path):
    intended, other = await run_in_threadpool(access_check, db_path, params.scenario == "failure")
    yield trace("会话绑定报告所有者", f"当前请求结果 HTTP {intended}")
    yield trace("跨会话资源访问", f"另一有效会话得到 HTTP {other}", "warning")
    yield {"type": "result", "title": "后端资源授权对照", "status": "completed" if intended == 200 and other == 404 else "failed",
           "cases": [{"label": "当前会话", "metrics": {"访问结果": intended}},
                     {"label": "不同所有者", "metrics": {"访问结果": other}}],
           "note": "浏览器持有随机会话凭据，数据库只存哈希。工具白名单见 L07；本地教学会话没有多人部署的账户生命周期。"}


def approval_check(path: Path, bad: bool):
    book = ReportBook(path)
    owner, report = seed(book)
    opened = ReportBook(path)
    updated = opened.edit(owner, report["id"], DraftEdit(version=1, text=f"{report['body']}\n\n人工校对通过。"))
    stale = 200
    try:
        opened.decide(owner, report["id"], Decision(version=1, approved=True))
    except ReportError as error:
        stale = error.status
    decision = Decision(version=2, approved=not bad)
    approved = opened.decide(owner, report["id"], decision)
    repeat = opened.decide(owner, report["id"], decision)
    try:
        export = opened.export(owner, report["id"])
    except ReportError:
        export = ""
    return report, updated, stale, approved, repeat, export


async def run_approval(params: OpsInput, _model, *, db_path: Path):
    report, updated, stale, decision, repeated, export = await run_in_threadpool(
        approval_check, db_path, params.scenario == "failure",
    )
    yield trace("重开存储", f"已恢复版本 {report['version']} 的待审稿件")
    yield trace("修订并重新审批", f"旧版本请求被拒绝（HTTP {stale}），当前稿件为 v{updated['version']}")
    yield trace("审批已处理", decision["state"])
    yield {"type": "result", "title": "版本绑定与幂等审批", "status": "completed", "cases": [
        {"label": "过期请求", "metrics": {"HTTP 状态": stale}},
        {"label": "当前版本审批", "metrics": {"状态": decision["state"], "重复请求结果一致": str(decision == repeated),
                                            "导出等于批准稿": str(export == updated["body"])},
         "output": export},
    ], "note": "持久化事务在校验所有者与版本后一次提交。审核拒绝时导出被阻断。"}


def lease_check(path: Path, cancel: bool):
    path.parent.mkdir(parents=True, exist_ok=True)
    job = uuid4().hex
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, state TEXT, attempts INTEGER, lease_until INTEGER, worker TEXT
        )""")
        db.execute("INSERT INTO jobs VALUES (?, 'queued', 0, 0, '')", (job,))

    def claim(worker: str, now: int) -> int:
        with closing(sqlite3.connect(path)) as db, db:
            return db.execute("""
                UPDATE jobs SET state='running', attempts=attempts+1, lease_until=?,worker=?
                WHERE id=? AND attempts<2 AND (state='queued' OR (state='running' AND lease_until<=?))
                """, (now + 10, worker, job, now)).rowcount
    first = claim("worker-a", 0)
    blocked = claim("worker-b", 5)
    if cancel:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE jobs SET state='cancelled' WHERE id=? AND state='running'", (job,))
    recovered = claim("worker-b", 11)
    with closing(sqlite3.connect(path)) as db, db:
        stale = db.execute("UPDATE jobs SET state='completed' WHERE id=? AND worker='worker-a' AND state='running' AND lease_until>11",
                           (job,)).rowcount
        db.execute("UPDATE jobs SET state='completed' WHERE id=? AND worker='worker-b' AND state='running'", (job,))
        attempts, state = db.execute("SELECT attempts,state FROM jobs WHERE id=?", (job,)).fetchone()
    return first, blocked, recovered, stale, attempts, state


async def run_queue(params: OpsInput, model, *, db_path: Path):
    first, blocked, recovered, stale, attempts, state = await run_in_threadpool(
        lease_check, db_path, params.scenario == "failure",
    )
    yield trace("任务入队与首个租约", f"领取 {first} 次")
    yield trace("租约内重复领取", f"第二 Worker 成功领取 {blocked} 次")
    yield trace("任务最终状态", state, "warning" if state == "cancelled" else "normal")
    cases = [
        {"label": "租约到期与后续领取", "metrics": {"重新领取": recovered, "过期 Worker 提交": stale}},
        {"label": "任务", "metrics": {"尝试次数": attempts, "终止状态": state}},
    ]
    if model:
        cases.append({"label": "Redis Stream 与计数限流", "metrics": await run_in_threadpool(redis_check, model, state)})
    yield {"type": "result", "title": "任务租约与取消恢复", "status": "completed", "cases": cases,
           "note": "SQLite 真实记录租约。时钟和 Worker 中断由教学样例注入，Redis 模式另外验证事件和计数限流。"}


async def run_model_route(params: OpsInput, _model):
    start = perf_counter()
    status = "primary"
    attempts = 0
    for attempts in (1, 2):
        if params.scenario == "compare":
            yield trace("主模型可用", "使用教学模拟模型返回结果")
            break
        yield trace("主模型 HTTP 429", f"第 {attempts} 次拒绝，模拟限流", "warning")
        if attempts == 1:
            await asyncio.sleep(0.05)
    else:
        status = "fallback"
        yield trace("打开断路器并降级", "主模型暂时停用，备用模拟模型完成")
    elapsed = round((perf_counter() - start) * 1000)
    yield {"type": "result", "title": "路由与降级记录", "status": "completed", "cases": [
        {"label": "本次路由", "metrics": {"使用模型": status, "主模型尝试": attempts, "总耗时": f"{elapsed} ms",
                                          "费用": "未测"}},
    ], "note": "429 与模型输出均为模拟。退避等待和耗时为实际执行。"}


async def run_load(params: OpsInput, _model, *, db_path: Path):
    book = ReportBook(db_path)
    owner = await run_in_threadpool(lambda: book.identity(book.session()))
    await run_in_threadpool(book.start, owner, ResearchRequest(question="预热", sources=["引用规范.md"], request_id=uuid4().hex))
    cases = []
    for size in (1, 5, 10):
        batch = uuid4().hex
        requests = [ResearchRequest(question="核对引用", sources=["引用规范.md"],
                                    request_id=batch if params.scenario == "failure" else f"{batch}-{index}")
                    for index in range(size)]
        start = perf_counter()
        reports = await asyncio.gather(*(run_in_threadpool(book.start, owner, item) for item in requests))
        duration = round((perf_counter() - start) * 1000, 2)
        unique = len({report["id"] for report in reports})
        yield trace(f"{size} 并发任务", f"{duration} ms · {unique} 个持久化任务")
        cases.append({"label": f"并发 {size}", "metrics": {"请求数": size, "不同任务 ID": unique, "批次耗时": f"{duration} ms"}})
    yield {"type": "result", "title": "并发写入与交付实验", "status": "completed", "cases": cases,
           "note": "预热后每组实际执行一次，测量单机 SQLite 业务层。Docker、PostgreSQL 与多机网络耗时未计入。"}
