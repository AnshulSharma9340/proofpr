"""The Claude Code CLI bridge drives our own agent loop end to end (needs the `claude` CLI, logged in).

Run with: python -m pytest -m cli
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from proofpr.harness.guardrails import Budget
from proofpr.harness.loop import Agent
from proofpr.harness.tools import Tool, obj
from proofpr.harness.trace import Trace


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("claude") is None, reason="claude CLI not installed")
def test_cli_bridge_runs_tools_and_finishes(tmp_path: Path):
    from proofpr.harness.cli_bridge import ClaudeCliLLM

    trace = Trace(tmp_path / "trace.jsonl")
    llm = ClaudeCliLLM(Budget(5.0), trace, effort="low", workdir=tmp_path / "cli")
    seen = []
    agent = Agent("probe", "You are a careful assistant inside a test harness.", [], llm, trace)
    agent.tools = [
        Tool("lookup", "Look up the secret word for a given key.",
             obj({"key": {"type": "string"}}, ["key"]),
             lambda inp: (seen.append(inp["key"]), "the secret word is 'mango'")[1]),
        Tool("finish", "Finish with the answer.", obj({"summary": {"type": "string"}}, ["summary"]),
             lambda inp: (agent.finish(inp["summary"]), "Done.")[1]),
    ]
    result = agent.run("Use the lookup tool with key 'alpha', then finish with the secret word as the summary.")
    assert result.status == "done", result
    assert seen == ["alpha"]
    assert "mango" in result.result.lower()
    assert result.turns >= 2  # the tool result really went back to the model on the same session
