from pathlib import Path
from time import perf_counter
from uuid import uuid4

from starlette.concurrency import run_in_threadpool

from agent_lab.labs.async_read import trace
from agent_lab.labs.reliability import OpsInput
from agent_lab.labs.team import handoff_graph, research, supervisor_graph, write
from agent_lab.reports import Decision, ReportBook, ResearchRequest


async def compare(params: OpsInput, _model):
    cases = []
    scenario = "failure" if params.scenario == "failure" else "compare"
    for label, build in (("单 Agent", None), ("固定流程", handoff_graph), ("多角色监督", supervisor_graph)):
        graph = build() if build else None
        state = {"scenario": scenario, "visits": []}
        start = perf_counter()
        if graph:
            state = await graph.ainvoke(state)
        else:
            update = research(state)
            state = {**state, **update, **write(update)}
        elapsed = round((perf_counter() - start) * 1000, 3)
        ready = bool(state.get("evidence"))
        yield trace(label, f"证据 {'可用' if ready else '不足'} · {elapsed} ms")
        cases.append({"label": label, "metrics": {"证据齐全": "是" if ready else "否",
                       "实测耗时": f"{elapsed} ms", "生成模型调用": 0, "Token 与费用": "未测"},
                      "output": state.get("draft", "")})
    yield {"type": "result", "title": "研究架构对照", "status": "completed", "cases": cases,
           "note": "在同一固定问题和资料规则上各测一次。可观察执行开销，模型质量和费用尚未测量。"}


def workflow(path: Path, refused: bool) -> tuple[dict, dict, str]:
    book = ReportBook(path)
    owner = book.identity(book.session())
    draft = book.start(owner, ResearchRequest(question="如何交付一份可追溯的研究报告？",
                       sources=["引用规范.md", "审批规则.md"], request_id=uuid4().hex))
    recovered = ReportBook(path)
    finalized = recovered.decide(owner, draft["id"], Decision(version=draft["version"], approved=not refused))
    exported = recovered.export(owner, draft["id"]) if not refused else ""
    return draft, finalized, exported


async def final_demo(params: OpsInput, _model, *, db_path: Path):
    draft, approved, exported = await run_in_threadpool(workflow, db_path, params.scenario == "failure")
    yield trace("检索并生成草稿", f"找到 {len(draft['evidence'])} 条带版本的证据")
    yield trace("重开数据库后审批", approved["state"])
    if exported:
        yield trace("导出批准版本", f"稿件版本 v{approved['approval_version']}")
    yield {"type": "result", "title": "研究报告交付验证", "status": "completed", "cases": [
        {"label": "待审稿件", "metrics": {"证据数": len(draft["evidence"]), "稿件版本": draft["version"]},
         "output": draft["body"]},
        {"label": "审批与导出", "metrics": {"终止状态": approved["state"], "可导出": "是" if exported else "否"},
         "output": exported},
    ], "note": "教学自动对照从指定资料组装离线草稿。手动审阅请使用本课的研究报告工作台。"}
