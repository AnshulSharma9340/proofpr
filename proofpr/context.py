"""Shared state of one scan."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import ScanConfig
from .harness.trace import Trace
from .sandbox.docker import Sandbox


@dataclass
class Finding:
    id: str
    check: str
    title: str
    severity: str
    location: str
    explanation: str
    technical_details: str
    proof_test: str
    pack: str = "other"
    status: str = "proven"  # proven -> fixed | unfixed
    proof_output: str = ""
    fixed_output: str = ""
    fix_summary: str = ""
    attempts: int = 0
    commit: str = ""
    last_feedback: str = ""


@dataclass
class ScanContext:
    scan_id: str
    cfg: ScanConfig
    root: Path
    repo_dir: Path
    proofs_dir: Path
    evidence_dir: Path
    trace: Trace
    sandbox: Sandbox | None = None
    facts: Any = None  # analysis.RepoFacts
    packs: list[Any] = field(default_factory=list)  # packs.Pack
    hints: list[Any] = field(default_factory=list)  # packs.Hint
    advisories: list[Any] = field(default_factory=list)  # packs.Advisory
    app_map: dict[str, Any] = field(default_factory=dict)
    explorer: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    smoke_tests: list[str] = field(default_factory=list)
    commit_sha: str = ""
    default_branch: str = "main"
    branch: str = ""
    notes: list[str] = field(default_factory=list)
