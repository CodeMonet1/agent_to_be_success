import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from agent_lab.knowledge import CORPUS, Retriever, default_corpus


class ReportError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class ResearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    question: str = Field(min_length=1, max_length=500)
    sources: list[str] = Field(min_length=1, max_length=len(CORPUS))
    request_id: str = Field(min_length=8, max_length=80)
    mode: Literal["offline", "live"] = "offline"


class DraftEdit(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    version: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=8000)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    approved: bool


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def format_sources(entries: list[dict]) -> str:
    return "\n\n## 来源\n\n" + "\n".join(
        f"- [{entry['citation']}] {entry['name']} · {entry['location']} · 版本 {entry['version']}"
        for entry in entries
    )


def make_draft(question: str, sources: list[str], uploaded: list | None = None):
    nodes = [node for node in default_corpus() if node.metadata["name"] in sources] + (uploaded or [])
    found = {node.metadata["name"] for node in nodes}
    if len(set(sources)) != len(sources) or set(sources) != found:
        raise ReportError("请选择不同且当前会话可访问的资料", 422)
    if len(nodes) > 1:
        retriever = Retriever(nodes)
        with retriever.collection() as (client, name):
            rank = retriever.hybrid(question, client, name)["重排序"]
        nodes = [retriever.nodes[key] for key, _score in rank]
    entries = [{"citation": index, "id": node.id_, "text": node.text, **node.metadata}
               for index, node in enumerate(nodes, 1)]
    body = "\n\n".join([f"# 研究草稿\n\n问题：{question}", "## 已核对资料",
                        *[f"- {entry['text']} [{entry['citation']}]" for entry in entries]])
    return body + format_sources(entries), entries


class ReportBook:
    SCHEMA = (
        "CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, bearer_hash TEXT UNIQUE NOT NULL)",
        """CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_id TEXT NOT NULL,
            question TEXT NOT NULL, state TEXT NOT NULL, version INTEGER NOT NULL,
            approval_version INTEGER, mode TEXT NOT NULL DEFAULT 'offline', UNIQUE(owner, request_id)
        )""",
        """CREATE TABLE IF NOT EXISTS drafts (
            report_id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL,
            evidence TEXT NOT NULL, PRIMARY KEY(report_id, version)
        )""",
    )

    def __init__(self, path: Path, postgres_url: str | None = None):
        self.path = path
        self.postgres_url = postgres_url
        self._ready = False
        self._schema_lock = Lock()

    @contextmanager
    def connection(self, *, write: bool = False):
        if self.postgres_url:
            import psycopg
            from psycopg.rows import dict_row

            with psycopg.connect(self.postgres_url, row_factory=dict_row, autocommit=True, connect_timeout=6) as connection:
                db = ReportConnection(connection, postgres=True)
                if not self._ready:
                    with connection.transaction():
                        db.execute("SELECT pg_advisory_xact_lock(817223016)")
                        self.ensure_schema(db)
                with connection.transaction():
                    yield db
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=8)) as connection, connection:
            connection.row_factory = sqlite3.Row
            db = ReportConnection(connection, postgres=False)
            self.ensure_schema(db)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def ensure_schema(self, db):
        with self._schema_lock:
            if not self._ready:
                for statement in self.SCHEMA:
                    db.execute(statement)
                if db.postgres:
                    db.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'offline'")
                elif "mode" not in {row["name"] for row in db.execute("PRAGMA table_info(reports)").fetchall()}:
                    db.execute("ALTER TABLE reports ADD COLUMN mode TEXT NOT NULL DEFAULT 'offline'")
                self._ready = True

    def session(self) -> str:
        token = secrets.token_urlsafe(32)
        with self.connection(write=True) as db:
            db.execute("INSERT INTO profiles VALUES (?, ?)", (uuid4().hex, token_hash(token)))
        return token

    def identity(self, token: str) -> str:
        with self.connection() as db:
            user = db.execute("SELECT id FROM profiles WHERE bearer_hash=?", (token_hash(token),)).fetchone()
        if user is None:
            raise ReportError("学习会话已失效", 401)
        return user["id"]

    @staticmethod
    def row(db, owner: str, report_id: str, *, lock: bool = False):
        query = "SELECT * FROM reports WHERE owner=? AND id=?"
        if lock and db.postgres:
            query += " FOR UPDATE"
        row = db.execute(query, (owner, report_id)).fetchone()
        if row is None:
            raise ReportError("研究任务不存在或当前会话无权查看", 404)
        return row

    def read(self, owner: str, report_id: str) -> dict:
        with self.connection() as db:
            report = self.row(db, owner, report_id)
            draft = db.execute("SELECT body,evidence FROM drafts WHERE report_id=? AND version=?",
                               (report_id, report["version"])).fetchone()
            return {**{key: report[key] for key in ("id", "question", "state", "version", "approval_version", "mode")},
                    "body": draft["body"], "evidence": json.loads(draft["evidence"])}

    def start(self, owner: str, request: ResearchRequest, prepared: tuple[str, list[dict]] | None = None) -> dict:
        body, evidence = prepared or make_draft(request.question, request.sources)
        with self.connection(write=True) as db:
            report_id = uuid4().hex
            created = db.execute("""INSERT INTO reports (id,owner,request_id,question,state,version,approval_version,mode)
                                  VALUES (?, ?, ?, ?, 'pending', 1, NULL, ?)
                                  ON CONFLICT(owner,request_id) DO NOTHING""",
                                 (report_id, owner, request.request_id, request.question, request.mode)).rowcount
            if created:
                db.execute("INSERT INTO drafts VALUES (?, 1, ?, ?)",
                           (report_id, body, json.dumps(evidence, ensure_ascii=False)))
            else:
                prior = db.execute("SELECT id FROM reports WHERE owner=? AND request_id=?",
                                   (owner, request.request_id)).fetchone()
                report_id = prior["id"]
        return self.read(owner, report_id)

    def existing(self, owner: str, request_id: str) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT id FROM reports WHERE owner=? AND request_id=?", (owner, request_id)).fetchone()
        return self.read(owner, row["id"]) if row else None

    def edit(self, owner: str, report_id: str, edit: DraftEdit) -> dict:
        with self.connection(write=True) as db:
            report = self.row(db, owner, report_id, lock=True)
            if report["version"] != edit.version or report["state"] != "pending":
                raise ReportError("稿件已更新或任务已结束，请刷新状态", 409)
            if edit.version >= 4:
                db.execute("UPDATE reports SET state='revision_exhausted' WHERE id=?", (report_id,))
            else:
                draft = db.execute("SELECT evidence FROM drafts WHERE report_id=? AND version=?",
                                   (report_id, edit.version)).fetchone()
                valid = {str(item["citation"]) for item in json.loads(draft["evidence"])}
                used = set(re.findall(r"\[(\d+)\]", edit.text))
                if not used or not used <= valid:
                    raise ReportError("正文需要引用当前证据，且引用编号必须有效", 422)
                version = edit.version + 1
                db.execute("INSERT INTO drafts VALUES (?, ?, ?, ?)", (report_id, version, edit.text, draft["evidence"]))
                db.execute("UPDATE reports SET version=?,approval_version=NULL WHERE id=?", (version, report_id))
        return self.read(owner, report_id)

    def decide(self, owner: str, report_id: str, decision: Decision) -> dict:
        state = "approved" if decision.approved else "rejected"
        with self.connection(write=True) as db:
            report = self.row(db, owner, report_id, lock=True)
            if report["state"] == state and report["approval_version"] == decision.version:
                pass
            elif report["version"] != decision.version or report["state"] != "pending":
                raise ReportError("审批已经处理或稿件版本已变化", 409)
            else:
                db.execute("UPDATE reports SET state=?,approval_version=? WHERE id=?",
                           (state, decision.version, report_id))
        return self.read(owner, report_id)

    def export(self, owner: str, report_id: str) -> str:
        with self.connection() as db:
            report = self.row(db, owner, report_id)
            if report["state"] != "approved":
                raise ReportError("只有批准版本可以导出", 409)
            approved = db.execute("SELECT body FROM drafts WHERE report_id=? AND version=?",
                                  (report_id, report["approval_version"])).fetchone()
            return approved["body"]

    def cancel(self, owner: str, report_id: str) -> dict:
        with self.connection(write=True) as db:
            report = self.row(db, owner, report_id, lock=True)
            if report["state"] == "pending":
                db.execute("UPDATE reports SET state='cancelled' WHERE id=?", (report_id,))
            elif report["state"] != "cancelled":
                raise ReportError("该报告任务已经结束", 409)
        return self.read(owner, report_id)


class ReportConnection:
    def __init__(self, connection, *, postgres: bool):
        self.raw = connection
        self.postgres = postgres

    def execute(self, statement: str, params=()):
        return self.raw.execute(statement.replace("?", "%s") if self.postgres else statement, params)
