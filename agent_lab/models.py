import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from time import perf_counter

import httpx


class ModelFailure(Exception):
    pass


@dataclass
class Generation:
    text: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    first_text_ms: int | None = None
    elapsed_ms: int = 0
    finish_reason: str | None = None

    def add(self, token: str, start: float) -> None:
        if token:
            if self.first_text_ms is None:
                self.first_text_ms = round((perf_counter() - start) * 1000)
            self.text += token


class DeepSeek:
    def __init__(self, base_url: str, model: str, key: str):
        self.endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self.name = model
        self._headers = {"Authorization": f"Bearer {key}"}

    async def events(self, messages: list[dict[str, str]], *, temperature: float, top_p: float,
                     max_tokens: int, structured: bool = False) -> AsyncIterator[dict]:
        payload = {
            "model": self.name, "messages": messages, "temperature": temperature, "top_p": top_p,
            "max_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True},
        }
        if structured:
            payload["response_format"] = {"type": "json_object"}
        data_lines = []
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10)) as client:
                async with client.stream("POST", self.endpoint, json=payload, headers=self._headers) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line.startswith("data:"):
                            data_lines.append(line[5:].lstrip())
                        elif not line and data_lines:
                            data = "\n".join(data_lines)
                            data_lines.clear()
                            if data == "[DONE]":
                                return
                            yield json.loads(data)
                    raise ModelFailure("模型连接在结束信号前中断")
        except httpx.HTTPStatusError as error:
            raise ModelFailure(f"模型接口返回 HTTP {error.response.status_code}") from error
        except (httpx.RequestError, ValueError) as error:
            raise ModelFailure("模型连接失败或返回了无效的流式数据") from error

    async def generate(self, messages: list[dict[str, str]], *, temperature: float, top_p: float,
                       max_tokens: int, structured: bool = False) -> AsyncIterator[tuple[str, Generation]]:
        result = Generation()
        start = perf_counter()
        async for event in self.events(messages, temperature=temperature, top_p=top_p,
                                       max_tokens=max_tokens, structured=structured):
            choices = event.get("choices") or []
            usage = event.get("usage")
            if isinstance(usage, dict):
                result.usage = {key: value for key, value in usage.items() if isinstance(value, int)}
            if choices:
                choice = choices[0]
                content = (choice.get("delta") or {}).get("content") or ""
                result.finish_reason = choice.get("finish_reason") or result.finish_reason
                result.add(content, start)
                if content:
                    yield content, result
        result.elapsed_ms = round((perf_counter() - start) * 1000)
        yield "", result

    async def choose_action(self, messages: list[dict], tools: list[dict], max_tokens: int) -> tuple[dict, int]:
        payload = {
            "model": self.name, "messages": messages, "temperature": 0.2, "max_tokens": max_tokens,
            "tools": tools, "tool_choice": "auto", "thinking": {"type": "disabled"},
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10)) as client:
                response = await client.post(self.endpoint, json=payload, headers=self._headers)
                response.raise_for_status()
                body = response.json()
                message = body["choices"][0]["message"]
                used = int((body.get("usage") or {}).get("total_tokens") or 0)
                return {
                    "role": "assistant", "content": message.get("content"),
                    "tool_calls": message.get("tool_calls") or [],
                }, used
        except httpx.HTTPStatusError as error:
            raise ModelFailure(f"工具调用模型返回 HTTP {error.response.status_code}") from error
        except (httpx.RequestError, ValueError, TypeError, KeyError, IndexError) as error:
            raise ModelFailure("工具调用模型返回无效响应或连接失败") from error


def make_model() -> DeepSeek | None:
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    model = os.getenv("DEEPSEEK_MODEL", "").strip()
    if not key or not model:
        return None
    return DeepSeek(os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com", model, key)
