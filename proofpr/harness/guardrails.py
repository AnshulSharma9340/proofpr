"""Guardrails: the per-scan spending cap and the loop detector.

There is no fixed step limit. The only hard stop is the user's spending cap;
the loop detector warns, then stops, an agent that keeps repeating one call.
"""

from __future__ import annotations

import json


class BudgetExceeded(Exception):
    pass


class LoopDetected(Exception):
    pass


class Budget:
    def __init__(self, cap_usd: float):
        self.cap_usd = cap_usd
        self.spent_usd = 0.0

    def add(self, usd: float) -> None:
        self.spent_usd += usd

    def check(self) -> None:
        if self.spent_usd >= self.cap_usd:
            raise BudgetExceeded(
                f"Spending cap reached: ${self.spent_usd:.2f} of ${self.cap_usd:.2f}"
            )

    @property
    def remaining_usd(self) -> float:
        return max(0.0, self.cap_usd - self.spent_usd)


class LoopDetector:
    """Watches for the exact same tool call repeated back to back."""

    def __init__(self, warn_at: int = 3, stop_at: int = 5):
        self.warn_at = warn_at
        self.stop_at = stop_at
        self._last: str | None = None
        self._count = 0

    def observe(self, name: str, tool_input: dict) -> str | None:
        key = name + json.dumps(tool_input, sort_keys=True, default=str)
        if key == self._last:
            self._count += 1
        else:
            self._last = key
            self._count = 1
        if self._count >= self.stop_at:
            raise LoopDetected(f"Agent repeated the same `{name}` call {self._count} times")
        if self._count >= self.warn_at:
            return (
                f"Harness note: you have made this exact `{name}` call {self._count} times in a row. "
                "It will not give a different result. Change your approach."
            )
        return None
