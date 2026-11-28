"""Scripted replay: a stand-in for the Claude API that replays pre-written agent turns.

Used by the tests and by `python -m proofpr demo`, which runs the whole pipeline on the
bundled demo app with real Docker, real tests and real git, but no API key or cost.
It is clearly labelled as a replay in the report: the agents' decisions are scripted.
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Callable, Union

from .harness.guardrails import Budget

Turn = Union[str, list, Callable[[list], Union[str, list]]]
_ids = itertools.count(1)


def _usage() -> NS:
    return NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)


class FakeLLM:
    """Replays a script per agent name. A turn is text, a list of (tool, input) calls, or a function of the messages."""

    def __init__(self, scripts: dict[str, list[Turn]], budget: Budget | None = None, cost_per_call: float = 0.0):
        self.scripts = {name: list(turns) for name, turns in scripts.items()}
        self.budget = budget or Budget(100.0)
        self.cost_per_call = cost_per_call
        self.calls: list[str] = []

    def call(self, *, agent: str, system: str, messages: list, tools: list[dict]):
        self.budget.check()
        self.budget.add(self.cost_per_call)
        self.calls.append(agent)
        turns = self.scripts.get(agent)
        if not turns:
            raise AssertionError(f"No scripted turn left for agent {agent!r}")
        turn = turns.pop(0)
        if callable(turn):
            turn = turn(messages)
        if isinstance(turn, str):
            return NS(content=[NS(type="text", text=turn)], stop_reason="end_turn", model="replay", usage=_usage())
        blocks = [NS(type="tool_use", id=f"toolu_{next(_ids)}", name=name, input=inp) for name, inp in turn]
        return NS(content=blocks, stop_reason="tool_use", model="replay", usage=_usage())


def last_tool_results(messages: list) -> list[dict]:
    for m in reversed(messages):
        if m["role"] == "user" and isinstance(m["content"], list):
            return m["content"]
    return []


# ---------------- the demo-app script ----------------

_H = 'import os, concurrent.futures as cf, httpx\nB = os.environ["BASE_URL"]\n'
_LOGIN = '''
def login():
    return httpx.post(B + "/api/login", json={"email": "alice@example.com", "password": "alice123"}, timeout=10).json()["token"]
'''
SMOKE = _H + _LOGIN + '''
def test_alice_can_log_in_and_read_her_notes():
    h = {"Authorization": "Bearer " + login()}
    assert httpx.get(B + "/api/notes", headers=h, timeout=10).status_code == 200
    assert httpx.get(B + "/api/notes/1", headers=h, timeout=10).status_code == 200

def test_alice_can_place_an_order():
    h = {"Authorization": "Bearer " + login()}
    assert httpx.post(B + "/api/orders", headers=h, json={"productId": "pen", "quantity": 1}, timeout=10).status_code == 200
'''
IDOR = _H + _LOGIN + '''
def test_users_cannot_read_each_others_notes():
    r = httpx.get(B + "/api/notes/2", headers={"Authorization": "Bearer " + login()}, timeout=10)
    assert r.status_code in (403, 404), f"Alice could read Bob's note: HTTP {r.status_code} {r.text}"
'''
CRASH = _H + _LOGIN + '''
def test_bad_profile_input_gets_4xx_and_server_survives():
    t = login()
    try:
        r = httpx.post(B + "/api/profile", json={}, headers={"Authorization": "Bearer " + t}, timeout=10)
        assert 400 <= r.status_code < 500, f"expected 4xx, got {r.status_code}"
    except httpx.HTTPError as e:
        raise AssertionError(f"the server died: {type(e).__name__}")
    assert httpx.get(B + "/health", timeout=5).status_code == 200
'''
DOUBLE = _H + _LOGIN + '''
def test_double_click_creates_one_order():
    h = {"Authorization": "Bearer " + login()}
    before = len(httpx.get(B + "/api/orders", headers=h, timeout=10).json())
    with cf.ThreadPoolExecutor(2) as ex:
        list(ex.map(lambda _: httpx.post(B + "/api/orders", headers=h, json={"productId": "pen", "quantity": 1}, timeout=10), range(2)))
    after = len(httpx.get(B + "/api/orders", headers=h, timeout=10).json())
    assert after - before <= 1, f"one double click created {after - before} orders"
'''


def _ok_then(next_turn):
    def turn(messages):
        for result in last_tool_results(messages):
            if result.get("is_error"):
                raise AssertionError(result["content"])
        return next_turn
    return turn


def _finding(check, title, severity, test, explanation, details):
    return ("report_finding", {"check": check, "title": title, "severity": severity, "location": "server.js",
                               "explanation": explanation, "technical_details": details, "proof_test": test})


def demo_scripts(with_retry: bool = True) -> dict[str, list]:
    """Agent turns for scanning demo-app: 3 proven bugs, 3 fixes (one needs a retry)."""
    fix_f3 = [("edit_file", {"path": "server.js",
                             "old_text": "app.post('/api/orders', auth, async (req, res) => {\n  const { productId, quantity } = req.body;",
                             "new_text": "const recentOrders = new Map();\n\napp.post('/api/orders', auth, async (req, res) => {\n"
                                         "  const { productId, quantity } = req.body;\n"
                                         "  const key = `${req.user.id}:${productId}:${quantity || 1}`;\n"
                                         "  if (Date.now() - (recentOrders.get(key) || 0) < 3000) {\n"
                                         "    return res.status(409).json({ error: 'Duplicate order ignored' });\n  }\n"
                                         "  recentOrders.set(key, Date.now());"})]
    scripts = {
        "mapper": [[("submit_app_map", {"app_map": {
            "framework": "express", "internal_port": 3000, "health_path": "/health", "env_vars": {},
            "auth": "POST /api/login returns a token; send it as Authorization: Bearer <token>",
            "test_accounts": [{"email": "alice@example.com", "password": "alice123"}, {"email": "bob@example.com", "password": "bob123"}],
        }})]],
        "tester": [
            [("write_test", {"name": "smoke_core", "code": SMOKE}), ("register_smoke_test", {"name": "smoke_core"})],
            _ok_then([("write_test", {"name": "idor_notes", "code": IDOR}),
                      _finding("idor", "Any logged-in user can read other users' private notes", "critical", "idor_notes",
                               "Anyone with an account can read every other user's private notes by changing a number in the address.",
                               "GET /api/notes/:id looks the note up by id only and never checks note.userId against the logged-in user.")]),
            _ok_then([("write_test", {"name": "crash_profile", "code": CRASH}),
                      _finding("crash_on_bad_input", "A profile update with missing fields crashes the whole server", "high", "crash_profile",
                               "One malformed request takes the app offline for every user until it restarts.",
                               "POST /api/profile calls name.trim() on undefined inside an async handler; Express 4 does not catch the rejection, so Node exits.")]),
            _ok_then([("write_test", {"name": "double_order", "code": DOUBLE}),
                      _finding("double_submit", "A double click on Buy creates two orders", "high", "double_order",
                               "Customers who double-click (or retry on a slow connection) are charged twice.",
                               "POST /api/orders has no idempotency key or duplicate check, and the button is not disabled.")]),
            _ok_then([("finish", {"summary": "3 proven (IDOR, crash on bad input, double submit)."})]),
        ],
        "fixer-F1-a1": [
            [("edit_file", {"path": "server.js",
                            "old_text": "  if (!note) return res.status(404).json({ error: 'Note not found' });\n  res.json(note);",
                            "new_text": "  if (!note || note.userId !== req.user.id) return res.status(404).json({ error: 'Note not found' });\n  res.json(note);"})],
            _ok_then([("rebuild_and_test", {})]),
            [("finish", {"summary": "A note is now returned only to the user who owns it; anyone else gets 404, so ids reveal nothing."})],
        ],
        "verifier-F1": [[("verdict", {"accept": True, "reason": "Adds the ownership check at the root cause; behaviour for owners is unchanged."})]],
        "fixer-F2-a1": ([[("edit_file", {"path": "server.js", "old_text": "  // save to db", "new_text": "  // save to db (TODO validate)"})],
                         [("finish", {"summary": "Added a note."})]] if with_retry else []),
        "fixer-F2-a2" if with_retry else "fixer-F2-a1": [
            [("edit_file", {"path": "server.js",
                            "old_text": "  const { name, bio } = req.body;\n  // save to db",
                            "new_text": "  const { name, bio } = req.body;\n"
                                        "  if (typeof name !== 'string' || !name.trim() || typeof bio !== 'string') {\n"
                                        "    return res.status(400).json({ error: 'name and bio must be text' });\n  }\n  // save to db"})],
            [("finish", {"summary": "Profile updates now reject missing or non-text fields with a clear 400 instead of crashing the server."})],
        ],
        "verifier-F2": [[("verdict", {"accept": True, "reason": "Validates input before use; the server stays up."})]],
        "fixer-F3-a1": [
            [*fix_f3],
            [("finish", {"summary": "The server now ignores an identical order from the same user within 3 seconds, so a double click creates one order."})],
        ],
        "verifier-F3": [[("verdict", {"accept": True, "reason": "Short-window duplicate check on the server; normal repeat purchases still work after 3 s."})]],
    }
    return {k: v for k, v in scripts.items() if v}


def prepare_demo_repo(src: Path, base: Path | None = None) -> Path:
    """A fresh git repo of the demo app. A fixed `base` keeps the same repo URL across demo runs,
    so the dashboard can show a score trend."""
    dst = (base or Path(tempfile.mkdtemp(prefix="proofpr-demo-"))) / "quicknotes"
    if dst.exists():
        shutil.rmtree(dst, onerror=_force_remove)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("node_modules", ".git"))
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=demo", "-c", "user.email=demo@example.com", "commit", "-q", "-m", "QuickNotes"]):
        subprocess.run(cmd, cwd=dst, check=True, capture_output=True)
    return dst


def _force_remove(func, path, _exc):
    """git marks object files read-only on Windows; clear the flag and retry."""
    import os
    import stat
    os.chmod(path, stat.S_IWRITE)
    func(path)
