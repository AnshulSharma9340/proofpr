"""An interrupted scan resumes from its checkpoint without redoing the Tester's work."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from proofpr.config import ScanConfig
from proofpr.orchestrator import CHECKPOINT, resume_scan, run_scan
from proofpr.replay import FakeLLM, demo_scripts, prepare_demo_repo

DEMO = Path(__file__).resolve().parents[1] / "demo-app"


@pytest.mark.docker
def test_scan_resumes_from_checkpoint(tmp_path: Path):
    repo = prepare_demo_repo(DEMO, tmp_path / "src")
    scripts = demo_scripts(with_retry=False)
    finding_phase = {k: v for k, v in scripts.items() if k in ("mapper", "tester")}
    fix_phase = {k: v for k, v in scripts.items() if k.startswith(("fixer", "verifier"))}

    cfg = ScanConfig(repo_url=str(repo), open_pr=False, workdir=tmp_path / "scans", fix_retries=1)
    first = run_scan(cfg, llm=FakeLLM(finding_phase), fix=False)  # "interrupted" right after proving
    checkpoint = json.loads((first.root / CHECKPOINT).read_text())
    # finish_scan always leaves a "finished" checkpoint; what matters is that nothing was fixed yet
    assert checkpoint["stage"] == "finished" and len(checkpoint["findings"]) == 3
    assert all(f["status"] == "proven" for f in checkpoint["findings"])

    llm = FakeLLM(fix_phase)
    resumed = resume_scan(first.root, llm=llm)
    assert not any(c.startswith(("mapper", "tester")) for c in llm.calls)  # the Tester was not rerun
    assert [f.status for f in resumed.findings] == ["fixed", "fixed", "fixed"]
    log = subprocess.run(["git", "log", "--oneline"], cwd=resumed.repo_dir, capture_output=True, text=True).stdout
    assert log.count("fix:") == 3
    final = json.loads((first.root / CHECKPOINT).read_text())
    assert final["stage"] == "finished" and all(f["status"] == "fixed" for f in final["findings"])
