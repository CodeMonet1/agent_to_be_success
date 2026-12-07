import asyncio
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AsyncInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "timeout", "cancel"] = "compare"
    delay_a: int = Field(420, ge=40, le=2000)
    delay_b: int = Field(680, ge=40, le=2000)


async def read_source(source: str, delay_ms: int) -> str:
    await asyncio.sleep(delay_ms / 1000)
    return source


def trace(title: str, detail: str, tone: str = "normal") -> dict:
    return {"type": "step", "title": title, "detail": detail, "tone": tone}


async def run(params: AsyncInput, _model):
    results = []
    for parallel in [False, True]:
        label = "并发读取" if parallel else "串行读取"
        yield trace(label, "读取 SRC-01 和 SRC-02，记录实际耗时")
        start = perf_counter()
        if parallel:
            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(read_source("SRC-01", params.delay_a)),
                    group.create_task(read_source("SRC-02", params.delay_b)),
                ]
            sources = [task.result() for task in tasks]
        else:
            sources = [
                await read_source("SRC-01", params.delay_a),
                await read_source("SRC-02", params.delay_b),
            ]
        elapsed = round((perf_counter() - start) * 1000)
        yield trace(f"{label}完成", f"{elapsed} ms · {'、'.join(sources)}")
        results.append({"label": label, "metrics": {"耗时": f"{elapsed} ms", "完成来源": len(sources)}})

    if params.scenario == "timeout":
        budget = params.delay_b // 2
        try:
            async with asyncio.timeout(budget / 1000):
                await read_source("SRC-02", params.delay_b)
        except TimeoutError:
            yield trace("读取超时", f"SRC-02 超过 {budget} ms，协程由超时上下文取消", "warning")
            results.append({"label": "超时实验", "metrics": {"预算": f"{budget} ms", "结果": "TimeoutError"}})
    elif params.scenario == "cancel":
        started = asyncio.Event()

        async def pending_read():
            started.set()
            return await read_source("SRC-02", params.delay_b)

        async with asyncio.TaskGroup() as group:
            task = group.create_task(pending_read())
            await started.wait()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        yield trace("读取已取消", "SRC-02 未返回结果，协程已退出", "warning")
        results.append({"label": "取消实验", "metrics": {"结果": "CancelledError", "完成来源": 0}})

    yield {"type": "result", "title": "资料读取对照", "status": "completed", "cases": results,
           "note": "资料 I/O 由 asyncio.sleep 模拟，表中的耗时来自本机实际执行。"}
