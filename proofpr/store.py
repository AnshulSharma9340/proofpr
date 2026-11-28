"""SQLite records for scans and findings. Evidence files live in each scan's folder."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .context import ScanContext

SCHEMA = """
CREATE TABLE IF NOT EXISTS scans (
    id TEXT PRIMARY KEY, repo_url TEXT, commit_sha TEXT, status TEXT,
    started REAL, finished REAL, cost_usd REAL,
    score_before INTEGER, score_after INTEGER, pr_url TEXT
);
CREATE TABLE IF NOT EXISTS findings (
    scan_id TEXT, id TEXT, check_name TEXT, title TEXT, severity TEXT,
    location TEXT, status TEXT, proof_test TEXT, attempts INTEGER, commit_sha TEXT,
    PRIMARY KEY (scan_id, id)
);
"""


def save(db_path: Path, ctx: ScanContext, *, status: str, started: float, finished: float,
         cost: float, before: int, after: int, pr_url: str | None) -> None:
    con = sqlite3.connect(db_path)
    try:
        con.executescript(SCHEMA)
        con.execute(
            "INSERT OR REPLACE INTO scans VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ctx.scan_id, ctx.cfg.repo_url, ctx.commit_sha, status, started, finished,
             round(cost, 4), before, after, pr_url),
        )
        for f in ctx.findings:
            con.execute(
                "INSERT OR REPLACE INTO findings VALUES (?,?,?,?,?,?,?,?,?,?)",
                (ctx.scan_id, f.id, f.check, f.title, f.severity, f.location, f.status,
                 f.proof_test, f.attempts, f.commit),
            )
        con.commit()
    finally:
        con.close()
