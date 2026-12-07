import asyncio
import json

import httpx

from agent_lab.models import DeepSeek


def test_deepseek_sse_usage_and_json_mode(monkeypatch):
    original_client = httpx.AsyncClient

    def handle(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-only"
        assert b'"response_format":{"type":"json_object"}' in request.content
        assert b'"include_usage":true' in request.content
        content = json.dumps({"choices": [{"delta": {"content": '{"ok":true}'}, "finish_reason": "stop"}]})
        return httpx.Response(200, text=(
            'data: {"choices":[{"delta":{"reasoning_content":"hidden"}}]}\n\n'
            f'data: {content}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":31,"completion_tokens":5}}\n\n'
            'data: [DONE]\n\n'
        ))

    def mock_client(**kwargs):
        return original_client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr("agent_lab.models.httpx.AsyncClient", mock_client)

    async def collect():
        model = DeepSeek("https://model.example/v1/", "configured", "test-only")
        return [pair async for pair in model.generate([{"role": "user", "content": "json"}],
                                                       temperature=0.2, top_p=1.0, max_tokens=50,
                                                       structured=True)]

    pairs = asyncio.run(collect())
    assert [chunk for chunk, _ in pairs] == ['{"ok":true}', ""]
    result = pairs[-1][1]
    assert result.first_text_ms is not None
    assert result.usage == {"prompt_tokens": 31, "completion_tokens": 5}
    assert result.finish_reason == "stop"
