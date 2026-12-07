import asyncio
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_lab.labs.async_read import trace


class StreamInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "interrupted"] = "compare"
    interval_ms: int = Field(150, ge=25, le=800)


async def run(params: StreamInput, _model):
    text = ["草稿应记录", "来源编号、", "文档版本", "及原文位置。"]
    start = perf_counter()
    yield trace("read 完成", "来源 SRC-01，开始生成草稿")
    first_text = None
    output = ""
    for chunk in text:
        await asyncio.sleep(params.interval_ms / 1000)
        first_text = first_text or round((perf_counter() - start) * 1000)
        output += chunk
        yield {"type": "chunk", "label": "SSE 草稿", "text": chunk}
        if params.scenario == "interrupted" and len(output) >= len(text[0] + text[1]):
            yield trace("生成失败", "两段文本已发送，任务未产出完整草稿", "warning")
            yield {"type": "result", "title": "流式生成中断", "status": "failed",
                   "cases": [{"label": "已生成内容", "metrics": {"首段": f"{first_text} ms"}, "output": output}],
                   "note": "这是模拟生成故障。连接成功接收了失败结果。"}
            return
    done = round((perf_counter() - start) * 1000)
    yield trace("draft 完成", f"已发送 {len(text)} 段正文，并结束任务")
    yield {
        "type": "result", "title": "流式与缓冲对照", "status": "completed",
        "cases": [
            {"label": "流式发送", "metrics": {"首段可发送": f"{first_text} ms", "完整输出": f"{done} ms"}, "output": output},
            {"label": "全量缓冲", "metrics": {"首段可发送": f"{done} ms", "计算口径": "用同次生成完成时间推算"}},
        ],
        "note": "文本和故障由固定脚本产生，耗时来自服务器。停止接收会断开浏览器连接，长任务持久化将在后续课程实现。",
    }
