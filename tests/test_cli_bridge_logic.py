"""CLI bridge decisions with a fake CLI: sessions, declined turns, sticky fallback. No real CLI calls."""

from __future__ import annotations

from pathlib import Path

import pytest

from proofpr.harness.guardrails import Budget
from proofpr.harness.trace import Trace


def _ok(calls=(), stops=0):
    return {"is_error": False, "subtype": "success", "total_cost_usd": 0.01, "safety_stops": stops,
            "structured_output": {"thinking": "t", "tool_calls": [{"name": n, "input": {}} for n in calls]},
            "usage": {}, "modelUsage": {"claude-opus-5-5": {}}}


DECLINED = {"is_error": True, "subtype": "success", "total_cost_usd": 0.0,
            "result": "API Error: Opus 5.5's safeguards flagged this message (https://www.anthropic.com/legal/aup)."}


@pytest.fixture
def bridge(tmp_path: Path, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: "claude")
    from proofpr.harness.cli_bridge import ClaudeCliLLM
    llm = ClaudeCliLLM(Budget(10), Trace(tmp_path / "t.jsonl"), workdir=tmp_path / "cli")
    llm.seen = []

    def fake_run(args, prompt):
        model = args[args.index("--model") + 1]
        resumed = "--resume" in args
        llm.seen.append((model, resumed))
        return llm.replies.pop(0)
    llm._run = fake_run
    return llm


TOOLS = [{"name": "go", "description": "d", "input_schema": {"type": "object"}}]


def test_resumes_the_same_session_and_sends_only_new_turns(bridge):
    bridge.replies = [_ok(["go"]), _ok([])]
    msgs = [{"role": "user", "content": "task"}]
    m1 = bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    assert m1.stop_reason == "tool_use" and m1.content[-1].name == "go"
    msgs += [{"role": "assistant", "content": m1.content},
             {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}]
    bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    assert bridge.seen == [("opus", False), ("opus", True)]


def test_declined_turn_is_retried_on_a_fallback_and_stays_there(bridge):
    bridge.replies = [_ok(["go"]), DECLINED, _ok(["go"]), _ok([])]
    msgs = [{"role": "user", "content": "task"}]
    bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    msgs += [{"role": "assistant", "content": []}, {"role": "user", "content": "next"}]
    m = bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    assert m.stop_reason == "tool_use"
    msgs += [{"role": "assistant", "content": []}, {"role": "user", "content": "again"}]
    bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    assert bridge.seen == [("opus", False), ("opus", True), ("claude-opus-4-8", True), ("claude-opus-4-8", True)]


def test_safety_stops_make_the_session_sticky_on_the_fallback(bridge):
    bridge.replies = [_ok(["go"], stops=2), _ok([])]
    msgs = [{"role": "user", "content": "task"}]
    bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    msgs += [{"role": "assistant", "content": []}, {"role": "user", "content": "next"}]
    bridge.call(agent="a", system="s", messages=msgs, tools=TOOLS)
    assert bridge.seen == [("opus", False), ("claude-opus-4-8", True)]


def test_all_models_declining_is_reported_as_a_refusal(bridge):
    bridge.replies = [DECLINED, DECLINED, DECLINED]
    m = bridge.call(agent="a", system="s", messages=[{"role": "user", "content": "task"}], tools=TOOLS)
    assert m.stop_reason == "refusal"
    assert [s[0] for s in bridge.seen] == ["opus", "claude-opus-4-8", "sonnet"]
