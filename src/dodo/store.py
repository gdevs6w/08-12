"""Состояние сервиса: SQLite для идемпотентности и JSONL для диагностики."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

STATUS_IN_PROGRESS = "in_progress"
STATUS_DONE = "done"


def report_key(report_name: str, csv_bytes: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(report_name.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(csv_bytes)
    return digest.hexdigest()


class Store:
    def __init__(self, db_path: Path, delivery_log: Path):
        self.db_path = db_path
        self.delivery_log = delivery_log
        db_path.parent.mkdir(parents=True, exist_ok=True)
        delivery_log.parent.mkdir(parents=True, exist_ok=True)
        with self._session() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS deliveries (
                    key TEXT PRIMARY KEY,
                    report TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @contextmanager
    def _session(self):
        connection = sqlite3.connect(self.db_path)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def claim(self, key: str, report: str) -> tuple[str, dict | None]:
        now = _now()
        with self._session() as connection:
            inserted = connection.execute(
                "INSERT OR IGNORE INTO deliveries"
                " (key, report, status, result, created_at, updated_at)"
                " VALUES (?, ?, ?, NULL, ?, ?)",
                (key, report, STATUS_IN_PROGRESS, now, now),
            ).rowcount
            if inserted:
                return "claimed", None
            status, result = connection.execute(
                "SELECT status, result FROM deliveries WHERE key = ?", (key,)
            ).fetchone()
        if status == STATUS_DONE and result:
            return STATUS_DONE, json.loads(result)
        return STATUS_IN_PROGRESS, None

    def reclaim(self, key: str) -> bool:
        with self._session() as connection:
            return bool(
                connection.execute(
                    "UPDATE deliveries SET status = ?, updated_at = ? WHERE key = ? AND status = ?",
                    (STATUS_IN_PROGRESS, _now(), key, STATUS_DONE),
                ).rowcount
            )

    def finish(self, key: str, result: dict) -> None:
        with self._session() as connection:
            connection.execute(
                "UPDATE deliveries SET status = ?, result = ?, updated_at = ? WHERE key = ?",
                (STATUS_DONE, json.dumps(result, ensure_ascii=False), _now(), key),
            )

    def release(self, key: str) -> None:
        with self._session() as connection:
            connection.execute("DELETE FROM deliveries WHERE key = ? AND result IS NULL", (key,))

    def log(self, report: str, key: str, delivery: dict) -> None:
        entry = {"timestamp": _now(), "report": report, "key": key, **delivery}
        with self.delivery_log.open("a", encoding="utf-8") as journal:
            journal.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def history(self, report: str | None = None, limit: int = 200) -> list[dict]:
        if not self.delivery_log.exists():
            return []
        lines = self.delivery_log.read_text(encoding="utf-8").splitlines()
        entries = [json.loads(line) for line in lines if line.strip()]
        if report:
            entries = [entry for entry in entries if entry["report"] == report]
        return entries[-limit:]


def _now() -> str:
    return datetime.now(UTC).isoformat()
