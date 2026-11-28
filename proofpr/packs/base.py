"""The pack interface. A pack groups checks; every check follows Detect -> Prove -> Fix -> Verify.

- `guidance` tells the Tester what to look for and how to prove it (dynamic proof tests).
- `hints()` are cheap deterministic leads (static code, served JS, a few HTTP probes) handed
  to the Tester so it starts from evidence instead of guessing.
- `advisories()` are configuration findings proven by deterministic evidence alone
  (e.g. "no CI workflow"). They are reported and scored, never auto-fixed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from ..analysis import RepoFacts


@dataclass
class Check:
    id: str
    pack: str
    title: str
    guidance: str
    default_severity: str = "medium"


@dataclass
class Hint:
    check: str
    where: str
    evidence: str


@dataclass
class Advisory:
    check: str
    pack: str
    title: str
    severity: str
    location: str
    explanation: str
    evidence: str
    recommendation: str


@dataclass
class Probe:
    """What a pack may use for dynamic hints: the app's base URL and the explorer's results."""
    base_url: str | None
    explorer: dict
    http: Callable[..., object] | None = None  # httpx-like request function


@dataclass
class Pack:
    name: str
    title: str
    checks: list[Check] = field(default_factory=list)
    tester_tools: tuple[str, ...] = ()  # extra harness tools this pack needs (Phase 2 stress tools)

    def hints(self, facts: "RepoFacts", probe: Probe) -> list[Hint]:
        return []

    def advisories(self, facts: "RepoFacts") -> list[Advisory]:
        return []
