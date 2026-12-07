"""Score two fixed teaching answers with the explicitly selected external judge."""

import argparse
import asyncio
import json
import os
from importlib.metadata import version
from pathlib import Path

from dotenv import load_dotenv

SAMPLES = (
    ("supported", "经人工批准的稿件才可导出。"),
    ("unsupported", "当前报告平均二十分钟可以批准。"),
)
QUESTION = "报告何时可以导出？"
CONTEXTS = ["研究报告须经人工批准。更改稿件内容后重新提交审批，只能导出批准的版本。"]


async def judge(engine: str, model: str, key: str):
    endpoint = os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
    if engine == "ragas":
        from openai import AsyncOpenAI
        from ragas.llms import llm_factory
        from ragas.metrics.collections import Faithfulness

        async with AsyncOpenAI(api_key=key, base_url=endpoint, timeout=30, max_retries=1) as client:
            scorer = Faithfulness(llm=llm_factory(model, client=client))
            for label, answer in SAMPLES:
                result = await scorer.ascore(user_input=QUESTION, response=answer, retrieved_contexts=CONTEXTS)
                yield {"sample": label, "answer": answer, "score": result.value}
    else:
        from deepeval.metrics import FaithfulnessMetric
        from deepeval.models import DeepEvalBaseLLM
        from deepeval.test_case import LLMTestCase
        from openai import AsyncOpenAI, OpenAI

        with OpenAI(api_key=key, base_url=endpoint, timeout=30, max_retries=1) as sync_client:
            async with AsyncOpenAI(api_key=key, base_url=endpoint, timeout=30, max_retries=1) as async_client:
                class JudgeModel(DeepEvalBaseLLM):
                    def load_model(self):
                        return sync_client

                    def get_model_name(self):
                        return model

                    def request(self, prompt, schema):
                        messages = [{"role": "user", "content": prompt}]
                        options = {"model": model, "messages": messages, "temperature": 0}
                        if schema:
                            messages.insert(0, {"role": "system",
                                                "content": f"Return JSON with this schema: {schema.model_json_schema()}"})
                            options["response_format"] = {"type": "json_object"}
                        return options

                    def generate(self, prompt, schema=None):
                        response = sync_client.chat.completions.create(**self.request(prompt, schema))
                        text = response.choices[0].message.content or ""
                        return schema.model_validate_json(text) if schema else text

                    async def a_generate(self, prompt, schema=None):
                        response = await async_client.chat.completions.create(**self.request(prompt, schema))
                        text = response.choices[0].message.content or ""
                        return schema.model_validate_json(text) if schema else text

                scorer = FaithfulnessMetric(model=JudgeModel())
                for label, answer in SAMPLES:
                    case = LLMTestCase(input=QUESTION, actual_output=answer, retrieval_context=CONTEXTS)
                    score = await scorer.a_measure(case, _show_indicator=False)
                    yield {"sample": label, "answer": answer, "score": score}


async def run(engine: str, output: Path):
    load_dotenv()
    key = os.getenv("DEEPSEEK_API_KEY")
    model = os.getenv("DEEPSEEK_MODEL")
    if not key or not model:
        raise SystemExit("请配置 DEEPSEEK_API_KEY 和 DEEPSEEK_MODEL。")
    os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "1"
    os.environ["RAGAS_DO_NOT_TRACK"] = "true"
    print("本次会发送两条固定样例，由评分器调用模型，可能产生费用。", flush=True)
    rows = [entry async for entry in judge(engine, model, key)]
    report = {"mode": "live", "engine": engine, "engine_version": version(engine), "model": model,
              "question": QUESTION, "sources": CONTEXTS, "sample_version": "faithfulness-v1", "rows": rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"报告已写入 {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="对两个固定样例进行付费模型评分")
    parser.add_argument("engine", choices=("ragas", "deepeval"))
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    asyncio.run(run(options.engine, options.output))
