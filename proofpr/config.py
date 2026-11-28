from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

MODEL = "claude-opus-5-5"

# USD per million tokens. Used for the spending cap and the cost line in the PR.
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
}

RUNNER_IMAGE = "proofpr-runner:0.1"

SEVERITY_WEIGHTS = {"critical": 40, "high": 25, "medium": 15, "low": 5}


@dataclass
class ScanConfig:
    repo_url: str
    max_cost_usd: float = 10.0
    fix_retries: int = 3
    effort: str = "high"
    open_pr: bool = True
    keep_sandbox: bool = False
    packs: list[str] | None = None  # None = every available pack
    use_verifier: bool = True  # False only for the ablation study
    via: str = "auto"  # api (ANTHROPIC_API_KEY) | cli (Claude Code CLI bridge) | auto (api if a key is set, else cli)
    # GitHub App mode: an installation token. Cloning and the PR then use it instead of the gh CLI.
    github_token: str | None = field(default=None, repr=False)
    workdir: Path = field(default_factory=lambda: Path("scans").resolve())
