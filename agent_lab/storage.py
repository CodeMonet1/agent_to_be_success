import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class RunStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=8)
        try:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS runs (
                        id TEXT PRIMARY KEY, lesson TEXT NOT NULL, mode TEXT NOT NULL,
                        created_at TEXT NOT NULL, details TEXT NOT NULL
                    )
                    """)
                connection.execute("""
                    CREATE INDEX IF NOT EXISTS runs_lesson_mode_date
                    ON runs (lesson, mode, created_at DESC)
                    """)
                yield connection
        finally:
            connection.close()

    def save(self, run: dict) -> None:
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO runs (id, lesson, mode, created_at, details) VALUES (?, ?, ?, ?, ?)",
                (run["id"], run["lesson"], run["mode"], run["created_at"],
                 json.dumps(run, ensure_ascii=False)),
            )

    def list(self, lesson_id: str, mode: str) -> list[dict]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT details FROM runs WHERE lesson = ? AND mode = ? ORDER BY created_at DESC LIMIT 10",
                (lesson_id, mode),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]
