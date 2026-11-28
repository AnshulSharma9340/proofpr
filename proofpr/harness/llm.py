"""The only place ProofPR talks to the Claude API."""

from __future__ import annotations

import time
from typing import Any

import anthropic

from ..config import MODEL, PRICES
from .guardrails import Budget
from .trace import Trace


def cost_of(usage: Any, model: str) -> float:
    """USD cost of one response. Unknown models (e.g. a refusal fallback) are priced as the default model."""
    p = PRICES.get(model, PRICES[MODEL])
    def tokens(name: str) -> int:
        return getattr(usage, name, 0) or 0
    return (
        tokens("input_tokens") * p["input"]
        + tokens("output_tokens") * p["output"]
        + tokens("cache_read_input_tokens") * p["cache_read"]
        + tokens("cache_creation_input_tokens") * p["cache_write"]
    ) / 1_000_000


class LLM:
    def __init__(self, budget: Budget, trace: Trace, effort: str = "high", model: str = MODEL,
                 client: anthropic.Anthropic | None = None):
        self.client = client or anthropic.Anthropic(max_retries=4)
        self.budget = budget
        self.trace = trace
        self.effort = effort
        self.model = model

    def call(self, *, agent: str, system: str, messages: list, tools: list[dict]) -> Any:
        self.budget.check()
        started = time.time()
        with self.client.beta.messages.stream(
            model=self.model,
            max_tokens=64000,
            system=system,
            messages=messages,
            tools=tools,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": self.effort},
            cache_control={"type": "ephemeral"},
            # If a safety classifier declines a turn, the API re-runs it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            message = stream.get_final_message()
            request_id = getattr(stream, "request_id", None)

        usd = cost_of(message.usage, message.model)
        self.budget.add(usd)
        u = message.usage
        self.trace.write(
            "model_call",
            agent=agent,
            model=message.model,
            stop_reason=message.stop_reason,
            input_tokens=getattr(u, "input_tokens", 0),
            output_tokens=getattr(u, "output_tokens", 0),
            cache_read_tokens=getattr(u, "cache_read_input_tokens", 0),
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0),
            cost_usd=round(usd, 5),
            total_spent_usd=round(self.budget.spent_usd, 4),
            seconds=round(time.time() - started, 2),
            thinking=[b.thinking for b in message.content if b.type == "thinking" and b.thinking],
            text=[b.text for b in message.content if b.type == "text"],
            request_id=request_id,
        )
        return message
