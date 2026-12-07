import asyncio
import math
import re
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_lab.labs.async_read import trace
from agent_lab.models import Generation


class BudgetInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field("如何判断一份研究草稿的引用是否可追溯？", min_length=1, max_length=2000)
    temperature: float = Field(0.2, ge=0, le=2)
    top_p: float = Field(0.9, gt=0, le=1)
    max_tokens: int = Field(160, ge=16, le=600)
    scenario: Literal["compare", "over-budget"] = "compare"


def estimate(text: str) -> int:
    latin_words = re.findall(r"[A-Za-z0-9_]+", text)
    remaining = re.sub(r"[A-Za-z0-9_]+|\s", "", text)
    return len(remaining) + sum(math.ceil(len(word) / 4) for word in latin_words)


async def simulate(messages, *, temperature, top_p, max_tokens):
    start = perf_counter()
    result = Generation()
    answer = (
        "核对每条结论是否对应一段原文。记录来源 ID、版本和位置，再判断原文是否真的支持结论。"
        if temperature <= 0.5 or top_p <= 0.5 else
        "从报告反向抽查引用链条。定位原文，核对证据与结论之间的关系，再标记待补证的内容。"
    )
    for index in range(0, min(len(answer), max_tokens), 5):
        await asyncio.sleep(0.025)
        token = answer[index:min(index + 5, max_tokens)]
        result.add(token, start)
        yield token, result
    result.usage = {"prompt_tokens": sum(estimate(item["content"]) for item in messages),
                    "completion_tokens": estimate(result.text)}
    result.elapsed_ms = round((perf_counter() - start) * 1000)
    result.finish_reason = "length" if len(answer) > max_tokens else "stop"
    yield "", result


async def run(params: BudgetInput, model):
    messages = [
        {"role": "system", "content": "你正在起草研究方法建议。请用中文简要作答，注明证据不足的情形。"},
        {"role": "user", "content": params.question},
    ]
    estimate_input = sum(estimate(item["content"]) for item in messages)
    input_budget = 24 if params.scenario == "over-budget" else 1600
    if estimate_input > input_budget:
        yield trace("输入超过预算", f"估算 {estimate_input} / {input_budget} Token，未发送模型请求", "warning")
        yield {"type": "result", "title": "请求已拦截", "status": "failed", "cases": [],
               "note": "输入预算使用教学估算。真实上下文窗口及 Token 数以模型接口为准。"}
        return

    cases = []
    generator = model.generate if model else simulate
    for label, temperature, top_p, max_tokens in [
        ("基线", 0.2, 1.0, 160),
        ("修改后", params.temperature, params.top_p, params.max_tokens),
    ]:
        yield trace(f"{label}开始生成", f"Temperature {temperature:g} · Top-p {top_p:g} · 输出预算 {max_tokens}")
        async for chunk, result in generator(messages, temperature=temperature, top_p=top_p, max_tokens=max_tokens):
            if chunk:
                yield {"type": "chunk", "label": label, "text": chunk}

        source = "接口" if model else "模拟"
        metrics = {
            "首字延迟": f"{result.first_text_ms} ms" if result.first_text_ms is not None else "未收到正文",
            "总耗时": f"{result.elapsed_ms} ms",
            f"输入 Token（{source}）": result.usage.get("prompt_tokens", "未返回"),
            f"输出 Token（{source}）": result.usage.get("completion_tokens", "未返回"),
            "结束原因": result.finish_reason or "未返回",
        }
        if not result.text:
            yield trace("模型未返回正文", "检查结束原因和输出预算", "warning")
        else:
            yield trace(f"{label}生成结束", f"{metrics['总耗时']} · {metrics['结束原因']}")
        cases.append({"label": label, "metrics": metrics, "output": result.text})
    yield {"type": "result", "title": "模型生成对照",
           "status": "completed" if all(case["output"] for case in cases) else "failed", "cases": cases,
           "note": (f"实际调用 {model.name}。缺失的 usage 按未返回显示。" if model else
                    "模拟模型使用固定文本与延迟。Token 是教学估算，耗时是本机观测值。")}
