from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_lab.labs.async_read import trace
from agent_lab.labs.model_budget import estimate


class ContextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "under-budget"] = "compare"
    budget: int = Field(180, ge=50, le=800)


ANCHORS = ("目标：草拟引用核对流程。", "硬约束：只能引用已提供的资料，保留来源 ID 和版本。")
HISTORY = [
    "初步讨论了参考资料的保存目录、命名规范和交付形式。",
    "讨论过用户偏好、表格样式、段落结构和不同页面间的导航关系。",
    "此前的一系列重复会议总结包括：颜色、布局、通知、人员分工、排版及偏好。",
] * 4
EVIDENCE = "证据 SRC-01 v2：草稿提交前记录来源及原文段落。"
SUMMARY = "历史摘要：前序讨论为交付格式，无新增事实。"


def fit_anchors(parts: list[str], budget: int) -> str | None:
    required = "\n".join(parts)
    return required if estimate(required) <= budget else None


async def run(params: ContextInput, _model):
    budget = 12 if params.scenario == "under-budget" else params.budget
    context = [*ANCHORS, EVIDENCE, *HISTORY]
    naive = ""
    for entry in reversed(context):
        candidate = f"{entry}\n{naive}"
        if estimate(candidate) > budget:
            break
        naive = candidate
    designed = fit_anchors([*ANCHORS, EVIDENCE], budget)
    if designed and estimate(f"{designed}\n{SUMMARY}") <= budget:
        designed = f"{designed}\n{SUMMARY}"
    yield trace("输入估算", f"原始上下文 {estimate(' '.join(context))} · 预算 {budget} Token")
    for label, value in [("保留最近历史", naive), ("保留目标、约束与证据", designed)]:
        yield trace(label, f"已组装 {estimate(value)} 个估算 Token" if value else "没有可提交的上下文", "normal" if value else "warning")
    cases = [{
        "label": label, "metrics": {"估算 Token": estimate(value or ""), "硬约束保留": "是" if value and ANCHORS[1] in value else "否",
                                   "证据保留": "是" if value and EVIDENCE in value else "否"}, "output": value or ""
    } for label, value in [("尾部截断", naive), ("优先保留关键上下文", designed)]]
    yield {"type": "result", "title": "上下文预算对照", "status": "completed" if designed else "failed",
           "cases": cases, "note": "硬约束过不了预算时停止组装。Token 为教学估算，摘要使用已知样例。"}
