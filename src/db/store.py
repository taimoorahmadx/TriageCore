"""SQLite persistence for QA decisions and incoming CI jobs."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

REPO_ROOT = Path(__file__).resolve().parents[2]
_INITIALIZED_PATHS: set[Path] = set()


class DecisionStore(Protocol):
    def save_decision(self, record: dict) -> int: ...

    def list_decisions(self, limit: int = 50, source: str | None = None) -> list[dict]: ...

    def save_ci_job(self, job: dict) -> int: ...


class SqliteStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        resolved = self.path.resolve()
        if resolved in _INITIALIZED_PATHS and resolved.exists():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA journal_mode=WAL;")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    case_id TEXT NOT NULL,
                    step_id TEXT,
                    status TEXT NOT NULL,
                    classification TEXT,
                    recommended_action TEXT,
                    confidence_score INTEGER,
                    evidence_json TEXT NOT NULL,
                    output_json TEXT,
                    details_json TEXT,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS ci_jobs (
                    id INTEGER PRIMARY KEY,
                    received_at TEXT NOT NULL,
                    delivery_id TEXT NOT NULL UNIQUE,
                    repo TEXT NOT NULL,
                    run_id INTEGER NOT NULL,
                    head_sha TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending'
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    trigger TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    run_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_runs_created ON runs (created_at DESC);
                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    alert_json TEXT NOT NULL
                );
                """
            )
        _INITIALIZED_PATHS.add(resolved)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000;")
        return connection

    @staticmethod
    def _dump(value: object) -> str:
        return json.dumps(value, ensure_ascii=False)

    def save_decision(self, record: dict) -> int:
        fields = (
            "created_at", "source", "run_id", "case_id", "step_id", "status",
            "classification", "recommended_action", "confidence_score", "evidence_json",
            "output_json", "details_json", "error",
        )
        values = [record.get(name) for name in fields]
        for index in (9, 10, 11):
            if values[index] is not None and not isinstance(values[index], str):
                values[index] = self._dump(values[index])
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                f"INSERT INTO decisions ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
                values,
            )
            return int(cursor.lastrowid)

    def list_decisions(self, limit: int = 50, source: str | None = None) -> list[dict]:
        query = "SELECT * FROM decisions"
        params: tuple[object, ...] = ()
        if source is not None:
            query += " WHERE source = ?"
            params = (source,)
        query += " ORDER BY id DESC LIMIT ?"
        params += (limit,)
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(query, params).fetchall()
        records = [dict(row) for row in rows]
        for record in records:
            for key in ("evidence_json", "output_json", "details_json"):
                raw = record.pop(key)
                record[key.removesuffix("_json")] = json.loads(raw) if raw is not None else None
        return records

    def save_ci_job(self, job: dict) -> int:
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO ci_jobs
                   (received_at, delivery_id, repo, run_id, head_sha, payload_json, state)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(delivery_id) DO NOTHING""",
                (
                    job.get("received_at") or datetime.now(timezone.utc).isoformat(),
                    job["delivery_id"], job["repo"], job["run_id"], job["head_sha"],
                    self._dump(job["payload_json"] if "payload_json" in job else job.get("payload")),
                    job.get("state", "pending"),
                ),
            )
            row = connection.execute(
                "SELECT id FROM ci_jobs WHERE delivery_id = ?", (job["delivery_id"],)
            ).fetchone()
            return int(row["id"])

    def update_ci_job_state(self, job_id: int, state: str) -> None:
        with closing(self._connect()) as connection, connection:
            connection.execute("UPDATE ci_jobs SET state = ? WHERE id = ?", (state, job_id))

    def save_run(self, run: dict) -> str:
        payload = self._dump(run)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO runs
                   (id, created_at, source, trigger, title, status, outcome, duration_ms, run_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     status = excluded.status,
                     outcome = excluded.outcome,
                     duration_ms = excluded.duration_ms,
                     run_json = excluded.run_json""",
                (
                    run["id"],
                    run["created_at"],
                    run["source"],
                    run["trigger"],
                    run["title"],
                    run["status"],
                    run["outcome"],
                    int(run["duration_ms"]),
                    payload,
                ),
            )
        return str(run["id"])

    def get_run(self, run_id: str) -> dict | None:
        with closing(self._connect()) as connection, connection:
            row = connection.execute("SELECT run_json FROM runs WHERE id = ?", (run_id,)).fetchone()
        return json.loads(row["run_json"]) if row is not None else None

    def list_runs(
        self,
        limit: int = 50,
        source: str | None = None,
        *,
        summary: bool = False,
    ) -> list[dict]:
        query = "SELECT run_json FROM runs"
        params: tuple[object, ...] = ()
        if source is not None:
            query += " WHERE source = ?"
            params = (source,)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params += (limit,)
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(query, params).fetchall()
        runs = [json.loads(row["run_json"]) for row in rows]
        if summary:
            for run in runs:
                for dec in run.get("decisions") or []:
                    dec["stages"] = []
                    dec["engine"] = None
        return runs

    def save_alert(self, alert: dict) -> str:
        created_at = datetime.now(timezone.utc).isoformat()
        payload = self._dump(alert)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO alerts (id, run_id, created_at, severity, alert_json)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     severity = excluded.severity,
                     alert_json = excluded.alert_json""",
                (alert["id"], alert["run_id"], created_at, alert["severity"], payload),
            )
        return str(alert["id"])

    def get_alert(self, alert_id: str) -> dict | None:
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT alert_json FROM alerts WHERE id = ?", (alert_id,)
            ).fetchone()
        return json.loads(row["alert_json"]) if row is not None else None


def default_store() -> SqliteStore:
    configured = os.environ.get("TRIAGECORE_DB_PATH")
    path = Path(configured) if configured else REPO_ROOT / "data" / "triagecore.sqlite3"
    return SqliteStore(path)
