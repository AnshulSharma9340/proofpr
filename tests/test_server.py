"""Dashboard API, job queue and GitHub App webhook: no Docker, no API key, no network."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from proofpr.server import github_app
from proofpr.server.app import create_app

SCAN = "20261129-010203-abcd"


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    monkeypatch.delenv("PROOFPR_DASHBOARD_TOKEN", raising=False)
    app = create_app(tmp_path, start_worker=False, runner=lambda job: "scan-x")
    return TestClient(app), tmp_path, app


def _signed(body: dict) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(b"s3cret", raw, hashlib.sha256).hexdigest()
    return raw, {"x-hub-signature-256": sig, "content-type": "application/json"}


def test_manual_scan_is_queued_and_validated(client):
    c, _, _ = client
    assert c.post("/api/scans", json={"repo_url": "not a url"}).status_code == 400
    r = c.post("/api/scans", json={"repo_url": "https://github.com/me/app", "max_cost": 2})
    assert r.status_code == 200
    jobs = c.get("/api/jobs").json()
    assert jobs[0]["status"] == "queued" and json.loads(jobs[0]["settings"]) == {"max_cost": 2}


def test_cross_site_writes_and_runaway_costs_are_refused(client):
    c, _, _ = client
    body = json.dumps({"repo_url": "https://github.com/me/app"})
    # a no-cors form/text post from another web page
    assert c.post("/api/scans", content=body, headers={"content-type": "text/plain"}).status_code == 415
    assert c.post("/api/scans", json={"repo_url": "https://github.com/me/app"},
                  headers={"origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/scans", json={"repo_url": "https://github.com/me/app"},
                  headers={"origin": "http://testserver"}).status_code == 200
    assert c.post("/api/scans", json={"repo_url": "https://github.com/me/app", "max_cost": 5000}).status_code == 400
    assert c.put("/api/settings", json={"repo_url": "https://github.com/me/app", "retries": 99}).status_code == 400


def test_webhook_rejects_bad_signatures(client):
    c, _, _ = client
    assert c.post("/webhooks/github", content=b"{}", headers={"x-github-event": "ping"}).status_code == 401
    raw, headers = _signed({"zen": "hi"})
    headers["x-hub-signature-256"] = "sha256=" + "0" * 64
    assert c.post("/webhooks/github", content=raw, headers={**headers, "x-github-event": "ping"}).status_code == 401


def test_install_and_push_events_queue_scans(client):
    c, _, _ = client
    raw, headers = _signed({"action": "created", "installation": {"id": 42},
                            "repositories": [{"full_name": "me/a"}, {"full_name": "me/b"}]})
    r = c.post("/webhooks/github", content=raw, headers={**headers, "x-github-event": "installation"}).json()
    assert len(r["queued"]) == 2
    push = {"ref": "refs/heads/main", "installation": {"id": 42}, "repository": {"full_name": "me/a", "default_branch": "main"}}
    raw, headers = _signed(push)
    assert len(c.post("/webhooks/github", content=raw, headers={**headers, "x-github-event": "push"}).json()["queued"]) == 1
    raw, headers = _signed({**push, "ref": "refs/heads/proofpr/scan-1"})
    assert c.post("/webhooks/github", content=raw, headers={**headers, "x-github-event": "push"}).json()["queued"] == []
    job = c.get("/api/jobs").json()[0]
    assert json.loads(job["settings"]) == {"installation_id": 42}


def test_scan_listing_detail_files_and_deletion(client):
    from proofpr.config import ScanConfig
    from proofpr.context import Finding, ScanContext
    from proofpr.harness.trace import Trace
    from proofpr import store
    c, tmp, _ = client
    folder = tmp / SCAN
    (folder / "evidence").mkdir(parents=True)
    (folder / "evidence" / "before-1.png").write_bytes(b"\x89PNG fake")
    (folder / "findings.json").write_text(json.dumps({"findings": [], "advisories": [], "score_before": {"overall": 60}}))
    (folder / "report.md").write_text("## report")
    (folder / "trace.jsonl").write_text(json.dumps({"kind": "model_call", "agent": "tester", "cost_usd": 0.1}) + "\n")
    (tmp / "secret.txt").write_text("nope")
    ctx = ScanContext(SCAN, ScanConfig(repo_url="https://github.com/me/app"), folder, folder / "repo", folder / "proofs",
                      folder / "evidence", Trace(folder / "t2.jsonl"))
    ctx.findings = [Finding("F1", "idor", "t", "critical", "x", "e", "d", "p", pack="security", status="fixed")]
    store.save(tmp / "proofpr.db", ctx, status="done", started=time.time(), finished=time.time(), cost=0.5, before=60, after=90, pr_url=None)

    scans = c.get("/api/scans").json()
    assert scans[0]["id"] == SCAN and scans[0]["fixed"] == 1
    detail = c.get(f"/api/scans/{SCAN}").json()
    assert detail["score_after"] == 90 and detail["screenshots"] == ["evidence/before-1.png"]
    assert c.get(f"/api/scans/{SCAN}/trace?agent=tester").json()[0]["cost_usd"] == 0.1
    assert c.get(f"/api/scans/{SCAN}/files/evidence/before-1.png").status_code == 200
    assert c.get(f"/api/scans/{SCAN}/files/../secret.txt").status_code == 404
    assert c.get("/api/scans/..%2F..%2Fetc").status_code in (400, 404)
    assert c.delete(f"/api/scans/{SCAN}").json() == {"deleted": SCAN}
    assert not folder.exists() and c.get("/api/scans").json() == []


def test_dashboard_token(client, monkeypatch):
    c, _, _ = client
    monkeypatch.setenv("PROOFPR_DASHBOARD_TOKEN", "tok")
    assert c.get("/api/jobs").status_code == 401
    assert c.get("/api/jobs", headers={"authorization": "Bearer tok"}).status_code == 200
    assert c.get("/api/health").status_code == 200


def test_settings_round_trip(client):
    c, _, _ = client
    assert c.put("/api/settings", json={"repo_url": "https://github.com/me/a", "plan": "gold"}).status_code == 400
    s = c.put("/api/settings", json={"repo_url": "https://github.com/me/a", "plan": "paid", "max_cost": 3}).json()
    assert s["plan"] == "paid" and s["max_cost"] == 3


def test_worker_runs_jobs(client):
    c, _, app = client
    c.post("/api/scans", json={"repo_url": "https://github.com/me/app"})
    thread = app.state.queue.start()
    for _ in range(50):
        job = c.get("/api/jobs").json()[0]
        if job["status"] == "done":
            break
        time.sleep(0.1)
    app.state.queue.stop()
    assert job["status"] == "done" and job["scan_id"] == "scan-x"


def test_open_pull_request_creates_or_updates():
    import httpx
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            prs = [{"number": 7, "html_url": "https://github.com/me/app/pull/7"}] if handler.exists else []
            return httpx.Response(200, json=prs)
        if request.method == "PATCH":
            return httpx.Response(200, json={})
        return httpx.Response(201, json={"html_url": "https://github.com/me/app/pull/8"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    handler.exists = False
    assert github_app.open_pull_request("me/app", "tok", "proofpr/scan-1", "main", "t", "b", client) == "https://github.com/me/app/pull/8"
    handler.exists = True
    assert github_app.open_pull_request("me/app", "tok", "proofpr/scan-1", "main", "t", "b2", client) == "https://github.com/me/app/pull/7"
    assert ("PATCH", "/repos/me/app/pulls/7") in calls


def test_github_app_jwt():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    token = github_app.app_jwt("12345", pem)
    claims = jwt.decode(token, key.public_key(), algorithms=["RS256"])
    assert claims["iss"] == "12345" and claims["exp"] - claims["iat"] == 600
    m = github_app.manifest("https://proofpr.example")
    assert m["hook_attributes"]["url"] == "https://proofpr.example/webhooks/github"
    assert m["default_permissions"] == {"contents": "write", "pull_requests": "write", "metadata": "read"}
