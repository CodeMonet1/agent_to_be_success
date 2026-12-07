import asyncio
import json
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent_lab.labs.async_read import trace
from agent_lab.labs.model_budget import estimate
from agent_lab.labs.workflow import DOCUMENTS


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "invalid", "failure", "duplicate"] = "compare"


class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=160)


class ReadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: Literal["SRC-01", "SRC-02"]


TOOLS = [
    {"type": "function", "function": {"name": "search_sources", "description": "查找可用于研究报告的来源编号",
                                     "parameters": SearchArgs.model_json_schema()}},
    {"type": "function", "function": {"name": "read_source", "description": "获取一个已知编号的资料原文",
                                     "parameters": ReadArgs.model_json_schema()}},
]
SYSTEM = ("你要为研究草稿核对引用。先搜索可用来源，再按观察读取原文。"
          "每步最多调用一个工具，依据工具返回决定下一步。结束时只概述已读取的资料并附来源编号。")
MAX_STEPS = 5
MAX_OUTPUT = 180
TOKEN_BUDGET = 4800


class ToolState(TypedDict):
    messages: list[dict]
    traces: list[dict]
    seen: list[str]
    step: int
    spent: int
    status: str
    answer: str


def simulated_action(messages: list[dict], scenario: str) -> dict:
    observations = [json.loads(item["content"]) for item in messages if item["role"] == "tool"]
    count = len(observations)
    if scenario == "duplicate" or not observations:
        arguments = {} if scenario == "invalid" else {"query": "来源"}
        name = "search_sources"
    elif observations[-1].get("ids"):
        name, arguments = "read_source", {"source_id": observations[-1]["ids"][0]}
    elif observations[-1].get("text"):
        observation = observations[-1]
        return {"role": "assistant", "content": f"{observation['text']} [{observation['source_id']}]"}
    elif observations[-1].get("error") == "invalid_arguments":
        name, arguments = "search_sources", {"query": "来源"}
    else:
        return {"role": "assistant", "content": "资料读取失败，暂时缺少可核对的原文。"}
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": f"sim-call-{count + 1}", "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    }]}


def execute(call: dict, scenario: str) -> tuple[str, dict]:
    function = call.get("function") or {}
    name = function.get("name", "")
    raw = function.get("arguments", "")
    if name not in ("search_sources", "read_source"):
        return name, {"error": "unknown_tool"}
    try:
        if name == "search_sources":
            args = SearchArgs.model_validate_json(raw)
            matches = [key for key, text in DOCUMENTS.items() if args.query in text]
            return name, {"ids": matches}
        args = ReadArgs.model_validate_json(raw)
        if scenario == "failure":
            return name, {"error": "source_unavailable"}
        return name, {"source_id": args.source_id, "text": DOCUMENTS[args.source_id]}
    except ValidationError:
        return name, {"error": "invalid_arguments"}


def initial_state() -> ToolState:
    return {
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": "请核对研究草稿的引用要求。"}],
        "step": 0, "spent": 0, "seen": [], "status": "running", "answer": "", "traces": [],
    }


def create_step(scenario: str, model, *, dispatch=None, tools=TOOLS):
    async def step(state: ToolState) -> dict:
        if state["step"] >= MAX_STEPS:
            return {"status": "step_budget"}
        messages = state["messages"]
        projected = estimate(json.dumps([messages, tools], ensure_ascii=False)) + MAX_OUTPUT
        if state["spent"] + projected > TOKEN_BUDGET:
            return {"status": "token_budget"}
        if model:
            async with asyncio.timeout(12):
                reply, usage = await model.choose_action(messages, tools, max_tokens=MAX_OUTPUT)
        else:
            reply, usage = simulated_action(messages, scenario), 0
        delta = {"step": state["step"] + 1, "spent": state["spent"] + (usage or projected)}
        calls = reply.get("tool_calls") or []
        if not calls:
            success = any(msg["role"] == "tool" and "source_id" in json.loads(msg["content"])
                          for msg in messages)
            return {**delta, "status": "answered" if success else "evidence_missing", "answer": reply.get("content") or ""}
        if len(calls) > 1:
            return {**delta, "status": "too_many_calls"}

        call = calls[0]
        function = call.get("function") or {}
        name = function.get("name", "")
        raw_arguments = function.get("arguments", "")
        try:
            normalized = json.dumps(json.loads(raw_arguments), sort_keys=True, ensure_ascii=False)
        except (TypeError, ValueError):
            normalized = str(raw_arguments)
        key = f"{name}:{normalized}"
        if key in state["seen"]:
            return {**delta, "status": "duplicate_call"}
        name, observation = await dispatch(call) if dispatch else execute(call, scenario)
        serialized = json.dumps(observation, ensure_ascii=False)
        tool_result = {"role": "tool", "tool_call_id": call["id"], "content": serialized}
        event = trace(name, f"{normalized[:160]} → {serialized}", "warning" if "error" in observation else "normal")
        return {**delta, "messages": [*messages, reply, tool_result], "seen": [*state["seen"], key],
                "traces": [*state["traces"], event]}
    return step


def continue_loop(state: ToolState) -> Literal["action", "__end__"]:
    return "action" if state["status"] == "running" else END


async def run(params: ToolInput, model):
    step = create_step(params.scenario, model)
    state = initial_state()
    while state["status"] == "running":
        before = len(state["traces"])
        state = {**state, **await step(state)}
        for event in state["traces"][before:]:
            yield event
    yield trace("手写循环结束", state["status"])

    builder = StateGraph(ToolState)
    builder.add_node("action", step)
    builder.add_edge(START, "action")
    builder.add_conditional_edges("action", continue_loop)
    graph = builder.compile()
    graph_state = initial_state()
    async for value in graph.astream(graph_state, stream_mode="values"):
        for event in value["traces"][len(graph_state["traces"]):]:
            yield event
        graph_state = value
    yield trace("LangGraph 循环结束", graph_state["status"], "normal" if graph_state["status"] == "answered" else "warning")
    cases = [
        {"label": label, "metrics": {"模型决策次数": result["step"], "终止状态": result["status"],
                                     "预算记账 Token": result["spent"]}, "output": result["answer"]}
        for label, result in [("手写循环", state), ("LangGraph", graph_state)]
    ]
    yield {"type": "result", "title": "工具循环对照",
           "status": "completed" if graph_state["status"] == "answered" else "failed", "cases": cases,
           "note": "两个实现共用工具与停止策略。预算优先使用接口 usage，缺少时使用保守估算。"}
