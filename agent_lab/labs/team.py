import asyncio
import json
import operator
from typing import Annotated, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send
from pydantic import BaseModel, ConfigDict, Field

from agent_lab.labs.async_read import trace
from agent_lab.labs.workflow import DOCUMENTS


class TeamInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "failure"] = "compare"


class TeamState(TypedDict, total=False):
    scenario: str
    evidence: list[str]
    draft: str
    approved: bool
    owner: str
    visits: Annotated[list[str], operator.add]


def research(state: TeamState) -> dict:
    return {"evidence": [] if state.get("scenario") == "failure" else ["SRC-01"], "visits": ["researcher"]}


def write(state: TeamState) -> dict:
    if not state["evidence"]:
        return {"draft": "证据不足", "visits": ["writer"]}
    return {"draft": f"{DOCUMENTS[state['evidence'][0]]} [{state['evidence'][0]}]", "visits": ["writer"]}


def review(state: TeamState) -> dict:
    return {"approved": bool(state["evidence"]), "visits": ["reviewer"]}


def supervisor(state: TeamState) -> Command[Literal["researcher", "writer", "reviewer", "__end__"]]:
    if "researcher" not in state["visits"]:
        role = "researcher"
    elif not state["evidence"] or "reviewer" in state["visits"]:
        role = END
    else:
        role = "reviewer" if "writer" in state["visits"] else "writer"
    return Command(goto=role, update={"visits": ["supervisor"], "owner": role})


def supervisor_graph():
    graph = StateGraph(TeamState)
    graph.add_node(supervisor)
    for name, action in [("researcher", research), ("writer", write), ("reviewer", review)]:
        graph.add_node(name, action)
        graph.add_edge(name, "supervisor")
    graph.add_edge(START, "supervisor")
    return graph.compile()


def researcher_handoff(state: TeamState) -> Command[Literal["writer", "__end__"]]:
    delta = research(state)
    target = "writer" if delta["evidence"] else END
    return Command(goto=target, update={**delta, "owner": target})


def writer_handoff(state: TeamState) -> Command[Literal["reviewer"]]:
    return Command(goto="reviewer", update={**write(state), "owner": "reviewer"})


def handoff_graph():
    graph = StateGraph(TeamState)
    graph.add_node("researcher", researcher_handoff)
    graph.add_node("writer", writer_handoff)
    graph.add_node("reviewer", review)
    graph.add_edge(START, "researcher")
    graph.add_edge("reviewer", END)
    return graph.compile()


async def compare_team(params: TeamInput, lead: str):
    results = {}
    strategies = {
        "Supervisor": supervisor_graph,
        "Handoff": handoff_graph,
    }
    for label in (lead, next(name for name in strategies if name != lead)):
        state: TeamState = {"scenario": params.scenario, "visits": []}
        async for update in strategies[label]().astream(state, stream_mode="values"):
            if update["visits"]:
                yield trace(f"{label} · {update['visits'][-1]}", f"下一接收角色 {update.get('owner', '未指定')}")
            state = update
        results[label] = state
    cases = [
        {"label": label, "metrics": {"调度路径": " → ".join(state["visits"]),
                                     "自动审校": "通过" if state.get("approved") else "未通过"},
         "output": state.get("draft", "未生成草稿")}
        for label, state in results.items()
    ]
    yield {"type": "result", "title": f"{lead} 协作路径", "status": "completed" if results[lead].get("approved") else "failed",
           "cases": cases, "note": "角色使用确定性规则与固定资料，审校只检查证据是否存在。"}


async def run_supervisor(params: TeamInput, _model):
    async for event in compare_team(params, "Supervisor"):
        yield event


async def run_handoff(params: TeamInput, _model):
    async for event in compare_team(params, "Handoff"):
        yield event


class ParallelState(TypedDict, total=False):
    routes: list[str]
    items: Annotated[list[dict], operator.add]
    merged: list[str]


def send_sources(state: ParallelState) -> list[Send]:
    return [Send("worker", {"source": source}) for source in state["routes"]]


async def worker(state: dict) -> dict:
    await asyncio.sleep(0.04)
    key = state["source"]
    text = DOCUMENTS.get(key)
    return {"items": [{"source": key, "text": text, "error": "" if text else "source_unavailable"}]}


def merge_sources(state: ParallelState) -> dict:
    return {"merged": sorted({item["source"] for item in state["items"] if item["text"]})}


async def run_send(params: TeamInput, _model):
    sources = ["SRC-01", "SRC-01", "SRC-99" if params.scenario == "failure" else "SRC-02"]
    graph = StateGraph(ParallelState)
    graph.add_node(worker)
    graph.add_node(merge_sources)
    graph.add_conditional_edges(START, send_sources, ["worker"])
    graph.add_edge("worker", "merge_sources")
    graph.add_edge("merge_sources", END)
    merged = await graph.compile().ainvoke({"routes": sources})
    raw = []
    for item in merged["items"]:
        raw.append(item["source"])
        yield trace(f"worker · {item['source']}", item["text"] or "来源不可用", "warning" if item["error"] else "normal")
    valid = merged["merged"]
    yield {"type": "result", "title": "动态并行汇聚", "status": "completed" if len(valid) > 1 else "failed",
           "cases": [
               {"label": "分支原始结果", "metrics": {"分支数": len(raw)}, "output": " · ".join(raw)},
               {"label": "Reducer 后的去重与容错", "metrics": {"有效来源": len(valid)}, "output": " · ".join(valid)},
           ], "note": "失败分支保留错误轨迹。汇聚仍保留其余已核查来源。"}


class ExtractState(TypedDict, total=False):
    source: str
    evidence: str
    scratch: str


def extract(state: ExtractState) -> dict:
    return {"evidence": DOCUMENTS.get(state["source"], ""), "scratch": "检索子图内部字段"}


def extraction_subgraph():
    child = StateGraph(ExtractState)
    child.add_node(extract)
    child.add_edge(START, "extract")
    child.add_edge("extract", END)
    return child.compile()


class OuterState(TypedDict, total=False):
    document: str
    excerpt: str


async def run_subgraph(params: TeamInput, _model):
    subgraph = extraction_subgraph()

    async def map_boundaries(state: OuterState):
        child = await subgraph.ainvoke({"source": state["document"]})
        return {"excerpt": child["evidence"]}

    parent = StateGraph(OuterState)
    parent.add_node(map_boundaries)
    parent.add_edge(START, "map_boundaries")
    parent.add_edge("map_boundaries", END)
    source = "SRC-99" if params.scenario == "failure" else "SRC-01"
    child = await subgraph.ainvoke({"source": source})
    outer = await parent.compile().ainvoke({"document": source})
    yield trace("子图执行", " · ".join(child))
    yield trace("父图投影", " · ".join(outer))
    yield {"type": "result", "title": "子图的输入与输出边界",
           "status": "completed" if outer["excerpt"] else "failed", "cases": [
               {"label": "调用子图", "metrics": {"字段数": len(child)}, "output": json.dumps(child, ensure_ascii=False)},
               {"label": "从父图调用并投影", "metrics": {"字段数": len(outer)}, "output": json.dumps(outer, ensure_ascii=False)},
           ], "note": "同一子图可独立执行或由父图映射调用。内部字段在父图中不可见。"}


class PlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "failure"] = "compare"
    max_steps: int = Field(4, ge=1, le=6)


class Plan(BaseModel):
    actions: list[Literal["SRC-01", "SRC-02", "SRC-99"]] = Field(min_length=1, max_length=3)


class PlanState(TypedDict):
    pending: list[str]
    evidence: list[str]
    remaining: int
    fallback: bool
    status: str


def act(state: PlanState) -> dict:
    target, *pending = state["pending"]
    evidence = list(state["evidence"])
    fallback = state["fallback"]
    if target in DOCUMENTS:
        evidence.append(target)
    elif fallback:
        pending.append("SRC-02")
        fallback = False
    return {"pending": pending, "evidence": evidence, "remaining": state["remaining"] - 1, "fallback": fallback}


def reconsider(state: PlanState) -> Command[Literal["execute", "__end__"]]:
    if len(state["evidence"]) >= 2:
        return Command(goto=END, update={"status": "evidence_ready"})
    if not state["pending"] or not state["remaining"]:
        return Command(goto=END, update={"status": "evidence_missing"})
    return Command(goto="execute")


async def run_plan(params: PlanInput, _model):
    graph = StateGraph(PlanState)
    graph.add_node("execute", act)
    graph.add_node("reconsider", reconsider)
    graph.add_edge(START, "execute")
    graph.add_edge("execute", "reconsider")
    plan = Plan(actions=["SRC-01", "SRC-99"])
    cases = []
    for label, fallback in [("固定计划", False), ("有限重规划", params.scenario == "compare")]:
        state: PlanState = {"pending": plan.actions, "evidence": [],
                            "remaining": params.max_steps, "fallback": fallback, "status": "running"}
        async for update in graph.compile().astream(state, stream_mode="values"):
            if update["remaining"] != state["remaining"]:
                yield trace(label, f"已核验 {'、'.join(update['evidence']) or '无'} · 剩余 {update['remaining']} 步")
            state = update
        cases.append({"label": label, "metrics": {"已核验来源数": len(state["evidence"]),
                      "已用步数": params.max_steps - state["remaining"], "终止状态": state["status"]},
                      "output": "、".join(state["evidence"])})
    yield {"type": "result", "title": "固定计划与有限重规划",
           "status": "completed" if state["status"] == "evidence_ready" else "failed", "cases": cases,
           "note": "使用已校验的教学计划。重规划保留已有证据，受剩余步数和备用来源可用性限制。"}
