import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from agent_lab.labs.async_read import trace


class PromptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case: Literal["direct", "insufficient", "conflict"] = "direct"
    scenario: Literal["compare", "repair", "exhausted"] = "compare"


FIXTURES = {
    "direct": ("研究草稿必须经过什么检查？",
               {"SRC-01": "草稿提交前，核对引用编号与来源、版本及原文位置。"}),
    "insufficient": ("上周有多少份报告通过审批？",
                     {"SRC-02": "审批只适用于当前稿件版本。此资料未包含审批数量。"}),
    "conflict": ("实验允许几次重试？",
                 {"SRC-03": "配置说明列出最多 1 次重试。", "SRC-04": "运行手册列出最多 2 次重试。"}),
}
EXPECTED = {"direct": "supported", "insufficient": "insufficient", "conflict": "conflict"}
SIMULATED = {
    "direct": {"status": "supported", "conclusion": "核对引用编号与来源、版本及原文位置", "citations": ["SRC-01"]},
    "insufficient": {"status": "insufficient", "conclusion": "现有资料未包含审批数量", "citations": []},
    "conflict": {"status": "conflict", "conclusion": "两份材料的重试次数不一致", "citations": ["SRC-03", "SRC-04"]},
}
PROMPTS = {
    "v1": "阅读给定资料，回答研究问题并用 JSON 返回结果。",
    "v2": (
        "你是研究草稿编辑。仅依据给定资料，使用 JSON 对象输出 status、conclusion、citations。"
        "status 只能是 supported、insufficient 或 conflict；conclusion 为简短中文；"
        "citations 只能含给定来源 ID。supported 至少引用一条，conflict 至少引用两条，"
        'insufficient 无法作结论时可返回空列表。示例：{"status":"insufficient","conclusion":"资料不足","citations":[]}。'
    ),
}


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["supported", "insufficient", "conflict"]
    conclusion: str = Field(min_length=1, max_length=300)
    citations: list[str] = Field(max_length=8)

    @model_validator(mode="after")
    def check_citations(self):
        required = {"supported": 1, "insufficient": 0, "conflict": 2}[self.status]
        if len(self.citations) < required or len(self.citations) != len(set(self.citations)):
            raise ValueError("引用数量不足或包含重复来源")
        return self


def validate_output(raw: str, sources: dict[str, str]) -> tuple[Draft | None, str]:
    try:
        draft = Draft.model_validate_json(raw)
    except ValidationError as error:
        problems = error.errors(include_url=False, include_context=False, include_input=False)
        return None, "；".join(f"{'.'.join(map(str, problem['loc'])) or 'JSON'} {problem['msg']}"
                              for problem in problems[:3])
    if unknown := set(draft.citations) - sources.keys():
        return None, f"引用了未知来源 {'、'.join(sorted(unknown))}"
    return draft, ""


async def run(params: PromptInput, model):
    question, sources = FIXTURES[params.case]
    yield {"type": "evidence", "question": question, "sources": sources}
    cases = []
    for version, system_prompt in PROMPTS.items():
        max_attempts = 1 if version == "v1" else 2
        outputs = []
        draft = None
        problem = ""
        messages = [{"role": "system", "content": system_prompt},
                    {"role": "user", "content": json.dumps({"问题": question, "资料": sources}, ensure_ascii=False)}]
        for attempt in range(1, max_attempts + 1):
            yield trace(f"Prompt {version} · 第 {attempt} 次", "生成草稿并校验 Schema 和引用 ID")
            if model:
                async for chunk, generation in model.generate(messages, temperature=0.2, top_p=1.0,
                                                              max_tokens=500, structured=True):
                    if chunk:
                        yield {"type": "chunk", "label": version, "text": chunk}
                raw = generation.text
            elif version == "v1":
                raw = json.dumps({"answer": SIMULATED[params.case]["conclusion"]}, ensure_ascii=False)
            elif params.scenario == "exhausted" or params.scenario == "repair" and attempt == 1:
                raw = '{"status":"supported","conclusion":"缺少可核查来源","citations":["UNKNOWN"]}'
            else:
                raw = json.dumps(SIMULATED[params.case], ensure_ascii=False)

            draft, problem = validate_output(raw, sources)
            outputs.append({"attempt": attempt, "text": raw, "error": problem})
            if draft:
                yield trace(f"{version} 通过校验", f"状态 {draft.status} · {len(draft.citations)} 条引用")
                break
            yield trace(f"{version} 校验失败", problem, "warning")
            if attempt < max_attempts:
                # Include the invalid draft as an assistant message for one bounded repair.
                messages.extend([{"role": "assistant", "content": raw},
                                 {"role": "user", "content": f"校验错误：{problem}。按原 Schema 修复 JSON。"}])

        cases.append({
            "label": version, "metrics": {
                "Schema 和引用": "通过" if draft else "失败", "尝试次数": len(outputs),
                "预期状态一致": ("是" if draft.status == EXPECTED[params.case] else "否") if draft else "不可判断",
            },
            "output": outputs[-1]["text"], "attempts": outputs, "prompt": system_prompt,
        })

    yield {"type": "result", "title": "Prompt 版本对照", "status": "completed" if draft else "failed",
           "cases": cases, "note": "引用存在性与预期状态均已检查。结论是否受原文支持需人工核对。"}
