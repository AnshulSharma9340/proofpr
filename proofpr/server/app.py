"""ProofPR web server: dashboard API, scan queue, and GitHub App webhooks.

    python -m proofpr serve            # http://127.0.0.1:8765

Optional env vars:
  PROOFPR_DASHBOARD_TOKEN   require `Authorization: Bearer <token>` on /api/* (set it whenever the server is not local-only)
  GITHUB_WEBHOOK_SECRET, GITHUB_APP_ID, GITHUB_APP_PRIVATE_KEY   GitHub App mode
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from ..config import ScanConfig
from . import github_app
from .jobs import Job, JobQueue

SCAN_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
DASHBOARD = Path(__file__).resolve().parents[2] / "dashboard" / "dist"


MAX_COST_CAP = float(os.environ.get("PROOFPR_MAX_COST_CAP", "50"))


def _check_limits(s: dict) -> None:
    if s.get("plan") not in (None, "free", "paid") or s.get("effort") not in (None, "low", "medium", "high", "xhigh", "max"):
        raise HTTPException(400, "bad plan or effort")
    try:
        if "max_cost" in s and not 0 < float(s["max_cost"]) <= MAX_COST_CAP:
            raise HTTPException(400, f"max_cost must be between 0 and {MAX_COST_CAP:g} USD")
        if "retries" in s and not 1 <= int(s["retries"]) <= 10:
            raise HTTPException(400, "retries must be 1-10")
    except (TypeError, ValueError):
        raise HTTPException(400, "max_cost and retries must be numbers")


def create_app(workdir: Path, start_worker: bool = True, runner=None) -> FastAPI:
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    scans_db = workdir / "proofpr.db"
    app = FastAPI(title="ProofPR", version="0.1.0")

    def run_job(job: Job) -> str:
        from ..orchestrator import run_scan
        s = {**queue.settings_for(job.repo_url), **json.loads(job.settings or "{}")}
        token = None
        if s.get("installation_id"):
            token = github_app.installation_token(int(s["installation_id"]))
        paid = s.get("plan") == "paid"
        cfg = ScanConfig(
            repo_url=job.repo_url, max_cost_usd=float(s.get("max_cost", 5.0)), fix_retries=int(s.get("retries", 3)),
            effort=s.get("effort", "high"), open_pr=paid, packs=s["packs"].split(",") if s.get("packs") else None,
            workdir=workdir, github_token=token,
        )
        return run_scan(cfg, fix=paid).scan_id

    queue = JobQueue(workdir / "server.db", runner or run_job)
    app.state.queue = queue
    if start_worker:
        queue.start()

    @app.middleware("http")
    async def require_token(request: Request, call_next):
        from fastapi.responses import JSONResponse
        path = request.url.path
        if path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            # Block cross-site requests: another web page must not be able to drive this server
            # through the user's browser. Writes need a JSON body and a same-origin Origin (if sent).
            origin = request.headers.get("origin")
            if origin and origin.split("://", 1)[-1] != request.headers.get("host", ""):
                return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
            if request.method in ("POST", "PUT", "PATCH") and not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"detail": "send JSON (Content-Type: application/json)"}, status_code=415)
        token = os.environ.get("PROOFPR_DASHBOARD_TOKEN")
        if token and path.startswith("/api/") and path != "/api/health":
            if request.headers.get("authorization") != f"Bearer {token}":
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
        return await call_next(request)

    def rows(sql: str, args: tuple = ()) -> list[dict]:
        if not scans_db.exists():
            return []
        con = sqlite3.connect(scans_db)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, args)]
        except sqlite3.OperationalError:
            return []
        finally:
            con.close()

    def scan_dir(scan_id: str) -> Path:
        if not SCAN_ID.match(scan_id):
            raise HTTPException(400, "bad scan id")
        path = workdir / scan_id
        if not path.is_dir():
            raise HTTPException(404, "no such scan")
        return path

    def read_json(path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/scans")
    def list_scans():
        scans = rows("SELECT * FROM scans ORDER BY started DESC")
        counts = {r["scan_id"]: r for r in rows(
            "SELECT scan_id, COUNT(*) AS findings, SUM(status='fixed') AS fixed FROM findings GROUP BY scan_id")}
        for s in scans:
            c = counts.get(s["id"], {})
            s["findings"] = c.get("findings", 0)
            s["fixed"] = c.get("fixed", 0) or 0
            s["replay"] = SCAN_ID.match(s["id"] or "") is not None and (workdir / s["id"] / "REPLAY").exists()
        return scans

    @app.get("/api/scans/{scan_id}")
    def get_scan(scan_id: str):
        path = scan_dir(scan_id)
        record = next(iter(rows("SELECT * FROM scans WHERE id=?", (scan_id,))), {"id": scan_id})
        saved = read_json(path / "findings.json", {})
        report = (path / "report.md").read_text(encoding="utf-8") if (path / "report.md").exists() else ""
        shots = sorted(p.relative_to(path).as_posix() for p in (path / "evidence").rglob("*.png"))
        return {**record, **saved, "report": report, "app_map": read_json(path / "app_map.json", {}),
                "screenshots": shots, "replay": (path / "REPLAY").exists()}

    @app.get("/api/scans/{scan_id}/trace")
    def get_trace(scan_id: str, agent: str | None = None, kind: str | None = None, limit: int = 2000):
        path = scan_dir(scan_id) / "trace.jsonl"
        events = []
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (agent and e.get("agent") != agent) or (kind and e.get("kind") != kind):
                    continue
                events.append(e)
        return events[-limit:]

    @app.get("/api/scans/{scan_id}/files/{rel:path}")
    def get_file(scan_id: str, rel: str):
        base = scan_dir(scan_id)
        target = (base / rel).resolve()
        allowed = [(base / "evidence").resolve(), (base / "proofs").resolve()]
        if not any(target.is_relative_to(a) for a in allowed) or not target.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(target)

    @app.delete("/api/scans/{scan_id}")
    def delete_scan(scan_id: str):
        path = scan_dir(scan_id)
        shutil.rmtree(path, ignore_errors=True)
        if scans_db.exists():
            con = sqlite3.connect(scans_db)
            with con:
                con.execute("DELETE FROM scans WHERE id=?", (scan_id,))
                con.execute("DELETE FROM findings WHERE scan_id=?", (scan_id,))
            con.close()
        return {"deleted": scan_id}

    @app.post("/api/scans")
    async def start_scan(request: Request):
        body = await request.json()
        repo_url = str(body.get("repo_url", "")).strip()
        if not re.match(r"^(https://github\.com/[\w.-]+/[\w.-]+?(\.git)?/?|[A-Za-z]:[\\/].+|/.+)$", repo_url):
            raise HTTPException(400, "repo_url must be a GitHub https URL (or a local path)")
        overrides = {k: body[k] for k in ("max_cost", "retries", "effort", "packs", "plan") if k in body}
        _check_limits(overrides)
        return {"job_id": queue.enqueue(repo_url, "manual", json.dumps(overrides))}

    @app.get("/api/jobs")
    def jobs():
        return queue.list()

    @app.get("/api/settings")
    def get_settings(repo_url: str):
        return queue.settings_for(repo_url)

    @app.put("/api/settings")
    async def put_settings(request: Request):
        s = await request.json()
        if not s.get("repo_url"):
            raise HTTPException(400, "repo_url is required")
        _check_limits(s)
        queue.save_settings({**queue.settings_for(s["repo_url"]), **s})
        return queue.settings_for(s["repo_url"])

    @app.get("/api/github/manifest")
    def get_manifest(base_url: str):
        return github_app.manifest(base_url.rstrip("/"))

    @app.post("/webhooks/github")
    async def webhook(request: Request):
        body = await request.body()
        secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
        if not github_app.verify_signature(secret, body, request.headers.get("x-hub-signature-256")):
            raise HTTPException(401, "bad signature")
        event = request.headers.get("x-github-event", "")
        payload = json.loads(body or b"{}")
        queued = []
        installation_id = (payload.get("installation") or {}).get("id")
        if event == "installation" and payload.get("action") == "created":
            repos = payload.get("repositories") or []
        elif event == "installation_repositories" and payload.get("action") == "added":
            repos = payload.get("repositories_added") or []
        elif event == "push":
            repo = payload.get("repository") or {}
            default = repo.get("default_branch", "main")
            settings = queue.settings_for(f"https://github.com/{repo.get('full_name')}")
            repos = [repo] if payload.get("ref") == f"refs/heads/{default}" and settings.get("scan_on_push", 1) else []
        else:
            repos = []
        for repo in repos:
            url = f"https://github.com/{repo['full_name']}"
            queued.append(queue.enqueue(url, event, json.dumps({"installation_id": installation_id})))
        return {"event": event, "queued": queued}

    if DASHBOARD.is_dir():
        app.mount("/", StaticFiles(directory=DASHBOARD, html=True), name="dashboard")
    else:
        @app.get("/", response_class=HTMLResponse)
        def no_dashboard():
            return ("<h1>ProofPR server is running</h1><p>The dashboard is not built yet: "
                    "<code>cd dashboard && npm install && npm run build</code>. The API is at <a href='/docs'>/docs</a>.</p>")

    return app
