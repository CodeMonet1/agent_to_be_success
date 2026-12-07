import asyncio
import json
import sys
from typing import Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel, ConfigDict

from agent_lab.labs.async_read import trace
from agent_lab.labs.tool_loop import create_step, initial_state


class McpInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "invalid"] = "compare"


async def run(params: McpInput, model):
    server = StdioServerParameters(command=sys.executable, args=["-m", "agent_lab.mcp_server"])
    async with stdio_client(server) as (reader, writer), ClientSession(reader, writer) as session:
        async with asyncio.timeout(12):
            initialized = await session.initialize()
            listed = await session.list_tools()
        cases = [{"label": "协议与发现", "metrics": {"协议版本": initialized.protocolVersion,
                                                    "已发现工具": len(listed.tools), "传输": "stdio"}}]
        # Yield after closing protocol context scopes, which are bound to this task.
        events = [trace("initialize", initialized.protocolVersion),
                  trace("list_tools", " · ".join(tool.name for tool in listed.tools))]
        if params.scenario == "invalid":
            result = await session.call_tool("read_source", {"source_id": "SRC-99"})
            status = "failed" if result.isError else "completed"
            events.append(trace("call_tool 返回", "参数违反来源编号 Schema", "warning"))
            cases.append({"label": "无效来源调用", "metrics": {"isError": str(result.isError)}})
        else:
            tools = [{"type": "function", "function": {"name": tool.name, "description": tool.description,
                                                       "parameters": tool.inputSchema}} for tool in listed.tools]
            allowed = {tool.name for tool in listed.tools}

            async def dispatch(call: dict) -> tuple[str, dict]:
                name = call["function"].get("name", "")
                if name not in allowed:
                    return name, {"error": "unknown_tool"}
                try:
                    args = json.loads(call["function"]["arguments"])
                except (KeyError, ValueError, TypeError):
                    return name, {"error": "invalid_arguments"}
                if not isinstance(args, dict):
                    return name, {"error": "invalid_arguments"}
                async with asyncio.timeout(6):
                    result = await session.call_tool(name, args)
                return name, {"error": "tool_error"} if result.isError else result.structuredContent or {}

            step = create_step("compare", model, dispatch=dispatch, tools=tools)
            state = initial_state()
            while state["status"] == "running":
                state = {**state, **await step(state)}
            events.extend(state["traces"])
            cases.append({"label": "发现后由模型选择工具",
                          "metrics": {"决策次数": state["step"], "终止状态": state["status"]}, "output": state["answer"]})
            status = "completed" if state["status"] == "answered" else "failed"
    for event in events:
        yield event
    yield {"type": "result", "title": "MCP 工具会话", "status": status, "cases": cases,
           "note": "工具通过官方 Python SDK 完成 stdio 往返。离线模式只模拟模型决策。"}
