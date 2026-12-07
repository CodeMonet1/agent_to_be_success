import asyncio
import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool

from agent_lab.curriculum import DEPENDENCIES, LESSONS, course_catalog, guide_for
from agent_lab.knowledge import semantic_config
from agent_lab.labs.evaluation import trace_service
from agent_lab.labs.forms import FORMS, LIVE_LESSONS, SEMANTIC_LESSONS
from agent_lab.labs.reliability import redis_service
from agent_lab.labs.registry import LABS, PERSISTENT_LABS
from agent_lab.models import ModelFailure, make_model
from agent_lab.report_api import report_api
from agent_lab.reports import ReportBook, ReportError
from agent_lab.storage import RunStore

ROOT = Path(__file__).resolve().parent.parent
LOGGER = logging.getLogger(__name__)
Mode = Literal["offline", "live"]


class RunPayload(BaseModel):
    mode: Mode = "offline"
    settings: dict


def event_line(event: dict, sse: bool) -> str:
    payload = json.dumps(event, ensure_ascii=False)
    return f"event: {event['type']}\ndata: {payload}\n\n" if sse else payload + "\n"


def create_app(db_path: Path | None = None) -> FastAPI:
    load_dotenv(ROOT / ".env")
    store = RunStore(db_path or Path(os.getenv("LAB_DB_PATH") or ROOT / "var" / "lab.sqlite3"))
    app = FastAPI(title="Agent 工程训练场", version="0.1.0")
    app.include_router(report_api(ReportBook(store.path.with_suffix(".research.sqlite3"),
                                            os.getenv("LAB_POSTGRES_URL"))))

    @app.exception_handler(ReportError)
    async def report_error(_request: Request, error: ReportError):
        return JSONResponse({"detail": str(error)}, status_code=error.status)

    def live_provider(lesson_id: str):
        if lesson_id in SEMANTIC_LESSONS:
            return semantic_config()
        if lesson_id == "L25":
            return trace_service()
        if lesson_id == "L28":
            return redis_service()
        return make_model() if lesson_id in LIVE_LESSONS else None

    live_lessons = LIVE_LESSONS | SEMANTIC_LESSONS | {"L25", "L28"}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "live_enabled": make_model() is not None}

    @app.get("/api/curriculum")
    def curriculum():
        return course_catalog()

    @app.get("/api/lessons/{lesson_id}")
    def lesson_detail(lesson_id: str):
        lesson = LESSONS.get(lesson_id)
        if lesson is None:
            raise HTTPException(404, "课程不存在")
        return {"lesson": lesson, "guide": guide_for(lesson_id) if lesson.available else None,
                "dependencies": DEPENDENCIES if lesson.available else {},
                "fields": FORMS.get(lesson_id, []),
                "supports_model": lesson_id in live_lessons, "live_enabled": live_provider(lesson_id) is not None}

    @app.get("/api/lessons/{lesson_id}/runs")
    def run_history(lesson_id: str, mode: Mode = "offline"):
        if lesson_id not in LESSONS:
            raise HTTPException(404, "课程不存在")
        return store.list(lesson_id, mode)

    @app.post("/api/lessons/{lesson_id}/runs")
    async def start_run(lesson_id: str, payload: RunPayload):
        if lesson_id not in LABS:
            raise HTTPException(404, "此课程尚未开放实验")
        if lesson_id not in live_lessons and payload.mode == "live":
            raise HTTPException(422, "此实验无需生成模型")
        model = None
        if payload.mode == "live":
            model = live_provider(lesson_id)
        if payload.mode == "live" and model is None:
            raise HTTPException(409, "此实验的真实模型或服务尚未配置")
        input_model, experiment = LABS[lesson_id]
        try:
            settings = input_model.model_validate(payload.settings)
        except ValidationError as error:
            raise HTTPException(422, error.errors(include_context=False, include_input=False,
                                                   include_url=False)) from error
        if model and lesson_id in ("L03", "L07", "L09") and settings.scenario != "compare":
            raise HTTPException(422, "模拟故障仅在离线模式下可用")
        sse = lesson_id == "L08"
        kwargs = ({"db_path": store.path.with_suffix(f".{PERSISTENT_LABS[lesson_id]}.sqlite3")}
                  if lesson_id in PERSISTENT_LABS else {})

        async def stream():
            run = {"id": uuid4().hex, "lesson": lesson_id, "mode": payload.mode,
                   "created_at": datetime.now(timezone.utc).isoformat(), "steps": [],
                   "settings": settings.model_dump(exclude={"file_content"}), "model": model.name if model else None}
            yield event_line({"type": "start", "mode": payload.mode, "id": run["id"]}, sse)
            try:
                async with asyncio.timeout(95):
                    async for event in experiment(settings, model, **kwargs):
                        match event["type"]:
                            case "result":
                                run["result"] = event
                            case "step":
                                run["steps"].append(event)
                            case "evidence":
                                run["evidence"] = event
                        if event["type"] != "result":
                            yield event_line(event, sse)
            except (ModelFailure, TimeoutError) as error:
                run["result"] = {"title": "实验未完成", "status": "failed", "cases": [],
                                 "note": str(error) if isinstance(error, ModelFailure) else "实验超过总执行预算"}
            except Exception:
                LOGGER.exception("Unexpected failure in lesson %s, run %s", lesson_id, run["id"])
                run["result"] = {"title": "实验未完成", "status": "failed", "cases": [],
                                 "note": "后端执行异常，请查看服务日志。"}
            try:
                await run_in_threadpool(store.save, run)
            except (OSError, sqlite3.Error):
                LOGGER.exception("Unable to save experiment %s", run["id"])
                yield event_line({"type": "error", "message": "实验记录保存失败"}, sse)
                return
            yield event_line({"type": "done", "run": run}, sse)

        return StreamingResponse(stream(), media_type="text/event-stream" if sse else "application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    dist = ROOT / "frontend" / "dist"
    if (dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="frontend-assets")

        @app.get("/", include_in_schema=False)
        @app.get("/roadmap", include_in_schema=False)
        @app.get("/lessons/{lesson_id}", include_in_schema=False)
        def frontend(lesson_id: str | None = None):
            return FileResponse(dist / "index.html")

    return app


app = create_app()
