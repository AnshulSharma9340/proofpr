"""A small persistent job queue: scans run one at a time in a background worker thread.

One worker keeps a single machine's Docker from being overloaded; jobs survive a restart
because they live in SQLite (queued jobs are picked up again, running ones are marked failed).
"""

from __future__ import annotations

import sqlite3
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_url TEXT NOT NULL,
    trigger TEXT,
    settings TEXT,
    status TEXT NOT NULL,          -- queued | running | done | failed
    scan_id TEXT,
    error TEXT,
    created REAL, started REAL, finished REAL
);
CREATE TABLE IF NOT EXISTS repo_settings (
    repo_url TEXT PRIMARY KEY,
    plan TEXT DEFAULT 'free',      -- free | paid
    max_cost REAL DEFAULT 5.0,
    retries INTEGER DEFAULT 3,
    effort TEXT DEFAULT 'high',
    packs TEXT,                    -- comma separated, NULL = all
    scan_on_push INTEGER DEFAULT 1
);
"""


@dataclass
class Job:
    id: int
    repo_url: str
    trigger: str
    settings: str
    status: str
    scan_id: str | None
    error: str | None
    created: float
    started: float | None
    finished: float | None


class JobQueue:
    def __init__(self, db_path: Path, runner: Callable[[Job], str]):
        self.db_path = db_path
        self.runner = runner
        self._wake = threading.Event()
        self._stop = False
        with self._db() as con:
            con.executescript(SCHEMA)
            con.execute("UPDATE jobs SET status='failed', error='server restarted during the scan' WHERE status='running'")

    def _db(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        return con

    def enqueue(self, repo_url: str, trigger: str, settings: str = "{}") -> int:
        with self._db() as con:
            cur = con.execute(
                "INSERT INTO jobs (repo_url, trigger, settings, status, created) VALUES (?,?,?,?,?)",
                (repo_url, trigger, settings, "queued", time.time()),
            )
            job_id = cur.lastrowid
        self._wake.set()
        return job_id

    def list(self, limit: int = 50) -> list[dict]:
        with self._db() as con:
            return [dict(r) for r in con.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,))]

    def settings_for(self, repo_url: str) -> dict:
        with self._db() as con:
            row = con.execute("SELECT * FROM repo_settings WHERE repo_url=?", (repo_url,)).fetchone()
        return dict(row) if row else {"repo_url": repo_url, "plan": "free", "max_cost": 5.0, "retries": 3,
                                      "effort": "high", "packs": None, "scan_on_push": 1}

    def save_settings(self, s: dict) -> None:
        with self._db() as con:
            con.execute(
                "INSERT OR REPLACE INTO repo_settings (repo_url, plan, max_cost, retries, effort, packs, scan_on_push) VALUES (?,?,?,?,?,?,?)",
                (s["repo_url"], s.get("plan", "free"), float(s.get("max_cost", 5.0)), int(s.get("retries", 3)),
                 s.get("effort", "high"), s.get("packs"), int(s.get("scan_on_push", 1))),
            )

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self._loop, name="proofpr-worker", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop = True
        self._wake.set()

    def _next(self) -> Job | None:
        with self._db() as con:
            row = con.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if not row:
                return None
            con.execute("UPDATE jobs SET status='running', started=? WHERE id=?", (time.time(), row["id"]))
        return Job(**{**dict(row), "status": "running"})

    def _loop(self) -> None:
        while not self._stop:
            job = self._next()
            if job is None:
                self._wake.wait(timeout=5)
                self._wake.clear()
                continue
            try:
                scan_id = self.runner(job)
                status, error = "done", None
            except Exception as e:
                scan_id, status, error = None, "failed", f"{type(e).__name__}: {e}\n{traceback.format_exc()[-2000:]}"
            with self._db() as con:
                con.execute("UPDATE jobs SET status=?, scan_id=?, error=?, finished=? WHERE id=?",
                            (status, scan_id, error, time.time(), job.id))
