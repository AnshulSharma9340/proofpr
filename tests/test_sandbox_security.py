"""The Fixer's shell must not be able to touch the repo's .git (hooks or config the host's git would run)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from proofpr.harness.trace import Trace
from proofpr.sandbox.docker import Sandbox

DEMO = Path(__file__).resolve().parents[1] / "demo-app"


@pytest.mark.docker
def test_run_shell_cannot_write_git_but_can_edit_code(tmp_path: Path):
    repo = tmp_path / "repo"
    shutil.copytree(DEMO, repo)
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init"]):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
    (tmp_path / "proofs").mkdir()
    (tmp_path / "evidence").mkdir()
    config_before = (repo / ".git" / "config").read_text()
    sb = Sandbox("sectest-" + tmp_path.name[-6:].lower().replace("_", ""), repo, tmp_path / "proofs", tmp_path / "evidence",
                 Trace(tmp_path / "trace.jsonl"))
    try:
        sb.setup()
        sb.configure(3000, "/health", {})
        ok, log = sb.build()
        assert ok, log
        code, out = sb.run_shell("echo '[core]\n\tfsmonitor = touch /tmp/pwned' >> .git/config; echo hi > .git/hooks/pre-commit")
        assert code != 0, out
        assert (repo / ".git" / "config").read_text() == config_before
        assert not (repo / ".git" / "hooks" / "pre-commit").exists()
        code, out = sb.run_shell("echo '// edited' >> server.js && node --check server.js && echo OK")
        assert code == 0 and "OK" in out
        assert (repo / "server.js").read_text().rstrip().endswith("// edited")
    finally:
        sb.teardown()
