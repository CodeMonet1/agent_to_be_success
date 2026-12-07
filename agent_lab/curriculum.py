from importlib.metadata import version
from pathlib import Path

from pydantic import BaseModel, ValidationError

from agent_lab.labs.registry import LABS


class Lesson(BaseModel):
    id: str
    title: str
    stage: str
    minutes: int
    prerequisites: list[str]
    available: bool


class Reference(BaseModel):
    title: str
    url: str


class StudyGuide(BaseModel):
    intro: str
    goals: list[str]
    principles: list[str]
    flow: list[str]
    lab: str
    code_file: str
    code: str
    failure: str
    comparison: str
    exercises: list[str]
    interview: list[str]
    checklist: list[str]
    references: list[Reference]


STAGES = {
    "A": ("编程与模型应用基础", [
        "Python 后端与异步基础", "大模型应用原理", "Prompt 与结构化输出",
    ]),
    "B": ("单 Agent 与执行流程", [
        "StateGraph 的状态、节点与边", "Reducer、消息合并与并行写入",
        "条件分支、循环、停止条件与执行预算", "Function Calling 与 ReAct",
        "SSE 与执行事件",
    ]),
    "C": ("工具、上下文与记忆", [
        "MCP 服务与 Agent 集成", "上下文工程", "检查点与短期状态", "长期记忆",
    ]),
    "D": ("真实资料与知识增强", [
        "文档接入与来源管理", "Embedding 与向量检索", "混合检索与重排序",
        "检索改进与证据不足处理", "LLM Wiki",
    ]),
    "E": ("多 Agent 与动态规划", [
        "Supervisor 中心调度", "Handoff 与控制权移交", "Send 并行研究与结果汇聚",
        "子图、状态边界与模块复用", "Plan-and-Execute 与重规划",
    ]),
    "F": ("评测与调试", [
        "自动化测试与评测集", "RAG 与 Agent 效果评测", "可观测性与问题归因",
    ]),
    "G": ("后端可靠性与交付", [
        "用户、资料与工具权限", "人工审批与幂等", "后台任务与取消恢复",
        "模型路由与故障治理", "部署与性能验证",
    ]),
    "H": ("对照实验与最终作品", [
        "架构对照实验", "可溯源、可审批的研究报告 Agent",
    ]),
}

DURATIONS = [220, 240, 260, 150, 150, 170, 210, 130, 240, 200, 190, 170, 150, 160, 150, 170, 160,
             140, 140, 160, 140, 170, 220, 260, 250, 160, 165, 170, 150, 180, 310, 440]
GUIDES = Path(__file__).parent / "guides"
DEPENDENCIES = {package: version(package) for package in (
    "fastapi", "pydantic", "httpx", "langgraph", "mcp", "langgraph-checkpoint-sqlite",
    "llama-index-core", "qdrant-client", "rank-bm25", "pypdf",
)}


def build_catalog() -> list[Lesson]:
    lessons = []
    for stage, (_, titles) in STAGES.items():
        for title in titles:
            number = len(lessons) + 1
            lesson_id = f"L{number:02}"
            lessons.append(Lesson(
                id=lesson_id, title=title, stage=stage, minutes=DURATIONS[number - 1],
                prerequisites=[f"L{number - 1:02}"] if number > 1 else [],
                available=lesson_id in LABS,
            ))
    return lessons


CATALOG = build_catalog()
LESSONS = {lesson.id: lesson for lesson in CATALOG}


def guide_for(lesson_id: str) -> StudyGuide:
    try:
        return StudyGuide.model_validate_json((GUIDES / f"{lesson_id}.json").read_text(encoding="utf8"))
    except (OSError, ValidationError) as error:
        raise RuntimeError(f"课程文档无法加载 {lesson_id}") from error


def course_catalog() -> dict:
    return {
        "title": "Agent 工程训练场",
        "weekly_hours": [12, 15],
        "stages": [
            {"id": stage, "title": title, "lessons": [item for item in CATALOG if item.stage == stage]}
            for stage, (title, _) in STAGES.items()
        ],
    }
