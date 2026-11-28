"""End-to-end scan of the demo app with a scripted model: real Docker, real git, no API key.

Exercises every pipeline stage, including a rejected fix attempt and its retry.
Run with: python -m pytest -m docker
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from proofpr.config import ScanConfig
from proofpr.orchestrator import run_scan

from .fakes import FakeLLM, last_tool_results

DEMO = Path(__file__).resolve().parents[1] / "demo-app"

SMOKE = '''
import os, httpx
B = os.environ["BASE_URL"]
def test_alice_can_log_in_and_read_her_notes():
    t = httpx.post(B + "/api/login", json={"email": "alice@example.com", "password": "alice123"}, timeout=10).json()["token"]
    r = httpx.get(B + "/api/notes", headers={"Authorization": "Bearer " + t}, timeout=10)
    assert r.status_code == 200 and len(r.json()) >= 1
    own = httpx.get(B + "/api/notes/1", headers={"Authorization": "Bearer " + t}, timeout=10)
    assert own.status_code == 200
'''

IDOR = '''
import os, httpx
B = os.environ["BASE_URL"]
def test_users_cannot_read_each_others_notes():
    t = httpx.post(B + "/api/login", json={"email": "alice@example.com", "password": "alice123"}, timeout=10).json()["token"]
    r = httpx.get(B + "/api/notes/2", headers={"Authorization": "Bearer " + t}, timeout=10)
    assert r.status_code in (403, 404), f"Alice could read Bob's note: HTTP {r.status_code} {r.text}"
'''

CRASH = '''
import os, httpx
B = os.environ["BASE_URL"]
def test_bad_profile_input_gets_4xx_and_server_survives():
    t = httpx.post(B + "/api/login", json={"email": "alice@example.com", "password": "alice123"}, timeout=10).json()["token"]
    try:
        r = httpx.post(B + "/api/profile", json={}, headers={"Authorization": "Bearer " + t}, timeout=10)
        assert 400 <= r.status_code < 500, f"expected 4xx, got {r.status_code}"
    except httpx.HTTPError as e:
        raise AssertionError(f"the server died: {type(e).__name__}")
    assert httpx.get(B + "/health", timeout=5).status_code == 200
'''


def _no_errors_then(next_turn):
    def turn(messages):
        for result in last_tool_results(messages):
            assert not result.get("is_error"), result["content"]
        return next_turn
    return turn


def _expect_feedback(next_turn):
    def turn(messages):
        assert "Feedback from attempt 1" in messages[0]["content"], "a retry must carry the previous attempt's feedback"
        return next_turn
    return turn


def _finding(check, title, severity, test):
    return ("report_finding", {
        "check": check, "title": title, "severity": severity, "location": "server.js",
        "explanation": f"{title}.", "technical_details": "see test", "proof_test": test,
    })


@pytest.mark.docker
def test_full_scan_with_scripted_agents(tmp_path: Path):
    repo = tmp_path / "demo"
    shutil.copytree(DEMO, repo)
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)

    scripts = {
        "mapper": [[("submit_app_map", {"app_map": {"framework": "express", "internal_port": 3000, "health_path": "/health", "env_vars": {}}})]],
        "tester": [
            [("write_test", {"name": "smoke_login", "code": SMOKE}), ("register_smoke_test", {"name": "smoke_login"})],
            _no_errors_then([("write_test", {"name": "idor_notes", "code": IDOR}),
                             _finding("idor", "Any user can read other users' notes", "critical", "idor_notes")]),
            _no_errors_then([("write_test", {"name": "crash_profile", "code": CRASH}),
                             _finding("crash_on_bad_input", "Bad profile input crashes the server", "high", "crash_profile")]),
            _no_errors_then([("finish", {"summary": "2 proven"})]),
        ],
        "fixer-F1-a1": [
            [("edit_file", {"path": "server.js",
                            "old_text": "  if (!note) return res.status(404).json({ error: 'Note not found' });\n  res.json(note);",
                            "new_text": "  if (!note || note.userId !== req.user.id) return res.status(404).json({ error: 'Note not found' });\n  res.json(note);"})],
            _no_errors_then([("rebuild_and_test", {})]),
            [("finish", {"summary": "A note is now only returned to the user who owns it."})],
        ],
        "verifier-F1": [[("verdict", {"accept": True, "reason": "Ownership check fixes the root cause."})]],
        # First attempt on F2 changes only a comment, so the harness must reject it and retry.
        "fixer-F2-a1": [
            [("edit_file", {"path": "server.js", "old_text": "  // save to db", "new_text": "  // save to db (validated)"})],
            [("finish", {"summary": "noop"})],
        ],
        "fixer-F2-a2": [
            _expect_feedback([("edit_file", {"path": "server.js",
                                             "old_text": "  const { name, bio } = req.body;\n  // save to db",
                                             "new_text": "  const { name, bio } = req.body;\n"
                                                         "  if (typeof name !== 'string' || typeof bio !== 'string') {\n"
                                                         "    return res.status(400).json({ error: 'name and bio must be text' });\n"
                                                         "  }\n  // save to db"})]),
            [("finish", {"summary": "Profile updates now reject missing or non-text fields with a 400."})],
        ],
        "verifier-F2": [[("verdict", {"accept": True, "reason": "Validates input before use."})]],
    }
    llm = FakeLLM(scripts)
    cfg = ScanConfig(repo_url=str(repo), open_pr=False, workdir=tmp_path / "scans", fix_retries=2)
    from proofpr.harness.trace import Trace  # noqa: F401  (trace is created per scan)
    ctx = run_scan(cfg, llm=llm)

    findings = {f.id: f for f in ctx.findings}
    assert set(findings) == {"F1", "F2"}, ctx.notes
    assert findings["F1"].status == "fixed" and findings["F1"].attempts == 1
    assert findings["F2"].status == "fixed" and findings["F2"].attempts == 2
    assert ctx.smoke_tests == ["smoke_login"]

    log = subprocess.run(["git", "log", "--oneline"], cwd=ctx.repo_dir, capture_output=True, text=True).stdout
    assert log.count("fix:") == 2
    assert (ctx.repo_dir / "proofpr-tests" / "test_idor_notes.py").exists()
    assert "(validated)" not in (ctx.repo_dir / "server.js").read_text()  # the rejected attempt was rolled back

    report = (ctx.root / "report.md").read_text(encoding="utf-8")
    assert "fixed 2" in report and "Configuration findings" in report
    saved = json.loads((ctx.root / "findings.json").read_text())
    assert saved["findings"][0]["status"] == "fixed"
    assert saved["score_after"]["security"] == 100 and saved["score_after"]["overall"] > saved["score_before"]["overall"]
    assert {"no_tests", "no_ci"} <= {a["check"] for a in saved["advisories"]}
    assert any(h["check"] == "leaked_secret" for h in saved["hints"])  # the admin key in app.js
    events = [json.loads(line)["kind"] for line in (ctx.root / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events.count("app_crash") >= 2  # the crash proof really crashed the app
