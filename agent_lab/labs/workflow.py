import asyncio
import json
import operator
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import HumanMessage
from langgraph.errors import InvalidUpdateError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ConfigDict, Field

from agent_lab.labs.async_read import trace


class GraphInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "missing"] = "compare"


class ResearchState(TypedDict, total=False):
    topic: str
    source: str
    evidence: str
    draft: str


DOCUMENTS = {
    "SRC-01": "研究草稿应保存来源编号、版本及段落位置。",
    "SRC-02": "批准动作仅适用于提交审核的当前稿件版本。",
}


def read(state: ResearchState) -> dict:
    return {"evidence": DOCUMENTS[state["source"]]}


def draft(state: ResearchState) -> dict:
    return {"draft": f"{state['evidence']} [{state['source']}]"}


async def run_graph(params: GraphInput, _model):
    initial = {"topic": "怎样让研究报告可核验？", "source": "SRC-99" if params.scenario == "missing" else "SRC-01"}
    builder = StateGraph(ResearchState)
    builder.add_node("read", read)
    builder.add_node("draft", draft)
    builder.add_edge(START, "read")
    builder.add_edge("read", "draft")
    builder.add_edge("draft", END)
    graph = builder.compile()
    yield trace("初始化状态", json.dumps(initial, ensure_ascii=False))
    cases = []
    try:
        async for step in graph.astream(initial, stream_mode="updates"):
            for name, delta in step.items():
                yield trace(name, json.dumps(delta, ensure_ascii=False))
                if name == "draft":
                    manual = {**initial, **read(initial)}
                    cases = [
                        {"label": "手写函数串联", "metrics": {"方式": "依次调用"}, "output": draft(manual)["draft"]},
                        {"label": "StateGraph", "metrics": {"节点": "read → draft"}, "output": delta["draft"]},
                    ]
    except KeyError:
        yield trace("资料读取失败", f"来源 {initial['source']} 不存在，draft 未执行", "warning")
    yield {"type": "result", "title": "状态图执行结果", "status": "completed" if cases else "failed",
           "cases": cases, "note": "节点返回的字典是状态增量。读取成功后，草稿节点收到合并后的状态。"}


class MergeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "overwrite"] = "compare"


class PlainNotes(TypedDict):
    notes: list[str]


class MergedNotes(TypedDict):
    notes: Annotated[list[str], operator.add]


async def parallel_graph(state_type):
    builder = StateGraph(state_type)

    async def branch_a(_state):
        await asyncio.sleep(0.04)
        return {"notes": ["SRC-01"]}

    async def branch_b(_state):
        await asyncio.sleep(0.025)
        return {"notes": ["SRC-02"]}

    builder.add_node("source_a", branch_a)
    builder.add_node("source_b", branch_b)
    builder.add_edge(START, "source_a")
    builder.add_edge(START, "source_b")
    builder.add_edge("source_a", END)
    builder.add_edge("source_b", END)
    return await builder.compile().ainvoke({"notes": []})


async def run_reducer(params: MergeInput, _model):
    cases = []
    try:
        await parallel_graph(PlainNotes)
    except InvalidUpdateError:
        yield trace("并发写入冲突", "同一步中，两个分支尝试更新未定义 Reducer 的 notes", "warning")
        cases.append({"label": "普通字段", "metrics": {"写入结果": "InvalidUpdateError"}})
    if params.scenario == "overwrite":
        yield {"type": "result", "title": "并发写入失败", "status": "failed", "cases": cases,
               "note": "恢复到「对比 Reducer」后可重新运行两条分支。"}
        return

    merged = await parallel_graph(MergedNotes)
    yield trace("Reducer 合并成功", " · ".join(merged["notes"]))
    original = HumanMessage(content="核对引用", id="question-1")
    updated = HumanMessage(content="核对引用和稿件版本", id="question-1")
    naive = [original] + [updated]
    consolidated = add_messages([original], [updated])
    yield trace("按消息 ID 归并", f"直接追加保留 {len(naive)} 条，add_messages 保留 {len(consolidated)} 条")
    cases.extend([
        {"label": "列表 Reducer", "metrics": {"保留来源数": len(merged["notes"])},
         "output": " · ".join(merged["notes"])},
        {"label": "消息按 ID 更新", "metrics": {"普通追加": len(naive), "add_messages": len(consolidated)},
         "output": str(consolidated[0].content)},
    ])
    yield {"type": "result", "title": "并发写入对照", "status": "completed", "cases": cases,
           "note": "分支只返回新增数据。追加列表时需为重复来源另设去重规则。"}


class RouteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "budget"] = "compare"
    max_attempts: int = Field(3, ge=1, le=5)


class RouteState(TypedDict, total=False):
    attempts: int
    max_attempts: int
    evidence_after: int
    source: str
    status: str


def search(state: RouteState) -> dict:
    attempts = state["attempts"] + 1
    return {"attempts": attempts, "source": "SRC-01" if attempts >= state["evidence_after"] else ""}


def choose_next(state: RouteState) -> Literal["complete", "stop", "search"]:
    if state["source"]:
        return "complete"
    return "stop" if state["attempts"] >= state["max_attempts"] else "search"


def complete(_state: RouteState) -> dict:
    return {"status": "evidence_ready"}


def stop(_state: RouteState) -> dict:
    return {"status": "budget_exhausted"}


async def run_routing(params: RouteInput, _model):
    builder = StateGraph(RouteState)
    for node in (search, complete, stop):
        builder.add_node(node)
    builder.add_edge(START, "search")
    builder.add_conditional_edges("search", choose_next)
    builder.add_edge("complete", END)
    builder.add_edge("stop", END)
    graph = builder.compile()
    cases = []
    early_or_missing = 2 if params.scenario == "compare" else params.max_attempts + 1
    for label, budget, evidence_after in [
        ("只检索一次", 1, 2), ("按预算重试", params.max_attempts, early_or_missing),
    ]:
        state: RouteState = {"attempts": 0, "max_attempts": budget, "evidence_after": evidence_after}
        async for step in graph.astream(state, config={"recursion_limit": 14}, stream_mode="values"):
            state = step
            if state["attempts"] and "status" not in state:
                yield trace(f"{label} · 第 {state['attempts']} 次", state["source"] or "没有找到证据")
        cases.append({"label": label, "metrics": {"实际检索次数": state["attempts"], "预算": budget,
                                                "终止状态": state["status"]}})
    succeeded = state["status"] == "evidence_ready"
    yield trace("检索结束", "找到带来源的证据" if succeeded else "达到步骤预算，保留证据不足状态",
                "normal" if succeeded else "warning")
    yield {"type": "result", "title": "条件路由对照", "status": "completed" if succeeded else "failed", "cases": cases,
           "note": "样例控制证据出现的轮次。业务预算决定是否继续，recursion_limit 为图执行提供兜底。"}
