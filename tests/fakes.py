"""A scripted stand-in for the Claude API, so the harness can be tested without a key or spend."""

from __future__ import annotations

import itertools
from types import SimpleNamespace as NS
from typing import Callable, Union

from proofpr.harness.guardrails import Budget

Turn = Union[str, list[tuple[str, dict]], Callable[[list], Union[str, list]]]
_ids = itertools.count(1)


def _usage() -> NS:
    return NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)


class FakeLLM:
    """Replays a script per agent name. A turn is text, a list of (tool, input) calls, or a function of the messages."""

    def __init__(self, scripts: dict[str, list[Turn]], budget: Budget | None = None):
        self.scripts = {name: list(turns) for name, turns in scripts.items()}
        self.budget = budget or Budget(100.0)
        self.calls: list[str] = []
        self.seen_messages: dict[str, list] = {}

    def call(self, *, agent: str, system: str, messages: list, tools: list[dict]):
        self.budget.check()
        self.budget.add(0.01)
        self.calls.append(agent)
        self.seen_messages[agent] = messages
        turns = self.scripts.get(agent)
        if not turns:
            raise AssertionError(f"No scripted turn left for agent {agent!r}")
        turn = turns.pop(0)
        if callable(turn):
            turn = turn(messages)
        if isinstance(turn, str):
            return NS(content=[NS(type="text", text=turn)], stop_reason="end_turn", model="fake", usage=_usage())
        blocks = [NS(type="tool_use", id=f"toolu_{next(_ids)}", name=name, input=inp) for name, inp in turn]
        return NS(content=blocks, stop_reason="tool_use", model="fake", usage=_usage())


def last_tool_results(messages: list) -> list[dict]:
    """The tool_result blocks from the most recent user turn."""
    for m in reversed(messages):
        if m["role"] == "user" and isinstance(m["content"], list):
            return m["content"]
    return []
