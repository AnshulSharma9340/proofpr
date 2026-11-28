"""Unit tests for the harness: no Docker, no API key."""

from __future__ import annotations

from pathlib import Path

import pytest

from proofpr.context import Finding
from proofpr.harness.guardrails import Budget, BudgetExceeded, LoopDetected, LoopDetector
from proofpr.harness.loop import Agent
from proofpr.harness.tools import Tool, ToolError, obj, validate
from proofpr.harness.tools.files import file_tools
from proofpr.harness.tools.proof import classify
from proofpr.harness.trace import Trace
from proofpr.publisher import owner_repo
from proofpr.scoring import score

from .fakes import FakeLLM, last_tool_results


def test_validate_accepts_and_rejects():
    schema = obj({"name": {"type": "string"}, "n": {"type": "integer"}, "mode": {"type": "string", "enum": ["a", "b"]}}, ["name"])
    assert validate(schema, {"name": "x", "n": 2, "mode": "a"}) is None
    assert "required" in validate(schema, {"n": 2})
    assert "integer" in validate(schema, {"name": "x", "n": "2"})
    assert "integer" in validate(schema, {"name": "x", "n": True})
    assert "one of" in validate(schema, {"name": "x", "mode": "c"})
    assert "not an allowed field" in validate(schema, {"name": "x", "extra": 1})


def test_classify_separates_real_failures_from_broken_tests():
    f = "FAILED test_x.py::test_y - "
    assert classify(0, "1 passed") == "passed"
    assert classify(1, f + "AssertionError: Alice read Bob's note") == "failed"
    assert classify(1, f + "assert 200 in (403, 404)") == "failed"
    assert classify(1, f + "Failed: server hung") == "failed"
    assert classify(1, f + "Asserti...") == "failed"  # a cut-off summary line
    assert classify(1, f + "httpx.ReadTimeout: timed out", crashed=False) == "failed"  # the app hung
    assert classify(1, f + "httpx.ConnectError: [Errno 111] refused") == "failed"  # the app crashed
    assert classify(1, f + "httpx.ConnectError: [Errno 111] refused", crashed=False) == "broken"  # wrong address
    assert classify(1, f + "AssertionError: server died: ConnectError", crashed=False) == "failed"
    # An exception raised on an `assert` line is still the test's own bug, not proof.
    assert classify(1, "    assert data['user_id'] == 1\nE   KeyError: 'user_id'\n" + f + "KeyError: 'user_id'") == "broken"
    assert classify(1, f + "NameError: name 'B' is not defined") == "broken"
    assert classify(1, f + "AssertionError: x\n" + f.replace("y", "z") + "TypeError: bad") == "broken"
    assert classify(1, "ERROR test_x.py::test_y - fixture 'client' not found") == "broken"
    assert classify(2, "ERROR collecting test_x.py SyntaxError") == "broken"
    assert classify(124, "stopped after 180 seconds") == "broken"


def test_restart_phases_are_chosen_by_function_name():
    from proofpr.harness.tools.proof import _phase_targets
    text = "def test_setup_cart():\n    pass\n\ndef test_cart_survives():\n    pass\n"
    setup, rest = _phase_targets(text, "test_cart_setup_lost.py")
    assert setup == ["/proofs/test_cart_setup_lost.py::test_setup_cart"]
    assert rest == ["/proofs/test_cart_setup_lost.py::test_cart_survives"]


def test_file_tools_stay_inside_the_repo(tmp_path: Path):
    (tmp_path / "a.js").write_text("const x = 1;\nconst y = 1;\n")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret")
    tools = {t.name: t for t in file_tools(tmp_path, writable=True)}
    with pytest.raises(ToolError):
        tools["read_file"].handler({"path": "../outside.txt"})
    with pytest.raises(ToolError):
        tools["read_file"].handler({"path": ".git/config"})
    with pytest.raises(ToolError):
        tools["edit_file"].handler({"path": "a.js", "old_text": "= 1", "new_text": "= 2"})  # not unique
    tools["edit_file"].handler({"path": "a.js", "old_text": "const x = 1", "new_text": "const x = 2"})
    assert (tmp_path / "a.js").read_text().startswith("const x = 2")
    assert "a.js:2:" in tools["search_code"].handler({"pattern": r"const y"})
    assert ".git" not in tools["list_files"].handler({})


def test_loop_detector_warns_then_stops():
    d = LoopDetector(warn_at=3, stop_at=5)
    assert d.observe("t", {"a": 1}) is None
    assert d.observe("t", {"a": 1}) is None
    assert "3 times" in d.observe("t", {"a": 1})
    d.observe("t", {"a": 1})
    with pytest.raises(LoopDetected):
        d.observe("t", {"a": 1})
    d2 = LoopDetector()
    for i in range(10):
        assert d2.observe("t", {"a": i}) is None


def test_budget_stops_at_cap():
    b = Budget(1.0)
    b.add(0.6)
    b.check()
    b.add(0.5)
    with pytest.raises(BudgetExceeded):
        b.check()


def _agent(tmp_path: Path, scripts: dict, tools: list[Tool]) -> tuple[Agent, FakeLLM]:
    llm = FakeLLM(scripts)
    agent = Agent("a", "system", [], llm, Trace(tmp_path / "trace.jsonl"))
    agent.tools = tools + [Tool("finish", "done", obj({"summary": {"type": "string"}}, ["summary"]),
                                lambda inp: (agent.finish(inp["summary"]), "Done.")[1])]
    return agent, llm


def test_agent_loop_runs_tools_reports_errors_and_finishes(tmp_path: Path):
    def boom(inp):
        raise ToolError("nope")

    def check_errors(messages):
        results = last_tool_results(messages)
        assert results[0]["is_error"] and "nope" in results[0]["content"]
        assert results[1]["is_error"] and "Invalid input" in results[1]["content"]
        assert results[2]["is_error"] and "Unknown tool" in results[2]["content"]
        return [("finish", {"summary": "all good"})]

    agent, llm = _agent(tmp_path, {"a": [
        [("boom", {}), ("echo", {"wrong": 1}), ("missing", {})],
        check_errors,
    ]}, [
        Tool("boom", "fails", obj({}), boom),
        Tool("echo", "echo", obj({"text": {"type": "string"}}, ["text"]), lambda inp: inp["text"]),
    ])
    result = agent.run("go")
    assert result.status == "done" and result.result == "all good"
    assert llm.calls == ["a", "a"]


def test_agent_is_nudged_when_it_stops_without_finishing(tmp_path: Path):
    agent, _ = _agent(tmp_path, {"a": ["I think I'm done.", [("finish", {"summary": "ok"})]]}, [])
    assert agent.run("go").status == "done"
    agent2, _ = _agent(tmp_path, {"a": ["no", "no", "no"]}, [])
    assert agent2.run("go").status == "no_finish"


def test_agent_loop_detector_stops_a_stuck_agent(tmp_path: Path):
    agent, _ = _agent(tmp_path, {"a": [[("echo", {"text": "x"})]] * 6},
                      [Tool("echo", "echo", obj({"text": {"type": "string"}}, ["text"]), lambda inp: inp["text"])])
    assert agent.run("go").status == "loop"


def _finding(fid, check, severity, pack, status="proven"):
    return Finding(fid, check, "t", severity, "x", "e", "d", "p", pack=pack, status=status)


def test_scoring_before_and_after():
    from proofpr.packs import Advisory
    findings = [_finding("F1", "idor", "critical", "security", "fixed"), _finding("F2", "crash_on_bad_input", "high", "api")]
    advisories = [Advisory("no_ci", "ops", "No CI", "low", "repo", "e", "ev", "r")]
    packs = ["security", "api", "ops"]
    before, after = score(findings, advisories, packs, False), score(findings, advisories, packs, True)
    assert before["security"] == 60 and before["api"] == 75 and before["ops"] == 95
    assert after["security"] == 100 and after["api"] == 75 and after["ops"] == 95
    assert after["overall"] > before["overall"]


def test_owner_repo_parsing():
    assert owner_repo("https://github.com/me/app") == "me/app"
    assert owner_repo("https://github.com/me/app.git") == "me/app"
    assert owner_repo("git@github.com:me/app.git") == "me/app"
    assert owner_repo("https://github.com/vercel/next.js") == "vercel/next.js"
    assert owner_repo("https://github.com/me/site.github.io.git") == "me/site.github.io"


def test_git_auth_never_puts_the_token_in_a_url(tmp_path: Path):
    from proofpr.publisher import auth_header, git
    args = auth_header("ghs_secret123")
    joined = " ".join(args)
    assert "ghs_secret123" not in joined and "extraheader=AUTHORIZATION: basic" in joined
    assert "credential.helper=" in args  # no fallback to another account's stored login
    with pytest.raises(RuntimeError) as e:
        git(tmp_path, "push", "origin", "nope", token="ghs_secret123")
    assert "ghs_secret123" not in str(e.value)


def test_hardened_git_still_works_on_a_real_repo(tmp_path: Path):
    import subprocess
    from proofpr.publisher import git
    (tmp_path / "a.txt").write_text("one\n")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init")
    (tmp_path / "a.txt").write_text("two\n")
    hook = tmp_path / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")  # a planted hook must not run
    hook.chmod(0o755)
    assert "+two" in git(tmp_path, "diff", "--no-ext-diff", "HEAD")
    git(tmp_path, "add", "-A")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "change")
    assert "change" in subprocess.run(["git", "log", "--oneline"], cwd=tmp_path, capture_output=True, text=True).stdout
    (tmp_path / "ignored.log").write_text("x")
    (tmp_path / ".gitignore").write_text("*.log\n")
    git(tmp_path, "clean", "-qfdX")
    assert not (tmp_path / "ignored.log").exists()


def test_npm_alias_target():
    from proofpr.packs.npm import _judge, alias_target
    assert alias_target("npm:@scope/pkg@^1.2") == "@scope/pkg"
    assert alias_target("npm:pkg@2") == "pkg" and alias_target("npm:pkg") == "pkg"
    assert _judge("@company/private-ui", {"exists": False}) is None
    assert _judge("expresss-auth-helperz", {"exists": False})["severity"] == "critical"
