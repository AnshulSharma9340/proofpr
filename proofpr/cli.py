"""Command line: `python -m proofpr scan <repo-url>` and `python -m proofpr doctor`."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import typer

from .config import ScanConfig

app = typer.Typer(add_completion=False, help="ProofPR: prove bugs, fix them, open a PR with the evidence.")


@app.command()
def scan(
    repo_url: str = typer.Argument(..., help="GitHub repo URL you own or are authorised to scan."),
    max_cost: float = typer.Option(10.0, help="Spending cap for this scan, in USD."),
    retries: int = typer.Option(3, help="Fix attempts per finding."),
    effort: str = typer.Option("high", help="Model effort: low, medium, high, xhigh or max (deep mode)."),
    no_pr: bool = typer.Option(False, "--no-pr", help="Do everything except opening the PR."),
    no_fix: bool = typer.Option(False, "--no-fix", help="Only find and prove; skip fixing."),
    keep: bool = typer.Option(False, "--keep", help="Keep the sandbox containers after the scan."),
    packs: str = typer.Option("", help="Comma-separated packs to run (default: all), e.g. security,api."),
    no_verifier: bool = typer.Option(False, "--no-verifier", help="Ablation only: skip the independent Verifier agent."),
    via: str = typer.Option("auto", help="Model backend: api (ANTHROPIC_API_KEY), cli (Claude Code CLI bridge), or auto."),
    github_account: str = typer.Option("", help="Clone, push and open the PR as this logged-in gh account (without switching gh's active account)."),
    workdir: Path = typer.Option(Path("scans"), help="Where scan folders are written."),
) -> None:
    """Scan a repo: map, boot, hunt, prove, fix, verify, open a PR."""
    problems = doctor_checks(via)
    token = account_token(github_account) if github_account else None
    if problems:
        for p in problems:
            typer.secho(f"  x {p}", fg="red")
        raise typer.Exit(1)
    from .orchestrator import run_scan

    cfg = ScanConfig(
        repo_url=repo_url,
        max_cost_usd=max_cost,
        fix_retries=retries,
        effort=effort,
        open_pr=not no_pr,
        keep_sandbox=keep,
        packs=[p.strip() for p in packs.split(",") if p.strip()] or None,
        use_verifier=not no_verifier,
        via=via,
        github_token=token,
        workdir=workdir.resolve(),
    )
    run_scan(cfg, fix=not no_fix)


def account_token(login: str) -> str:
    """The stored token of a logged-in gh account, read without changing gh's active account."""
    out = subprocess.run(["gh", "auth", "token", "-u", login], capture_output=True, text=True)
    token = out.stdout.strip()
    if out.returncode != 0 or not token:
        typer.secho(f"gh has no login for {login}. Run: gh auth login (as {login})", fg="red")
        raise typer.Exit(1)
    return token


@app.command()
def resume(
    scan_id: str = typer.Argument(..., help="The scan folder name, e.g. 20261129-014917-c4ea."),
    github_account: str = typer.Option("", help="gh account to push and open the PR as."),
    retry_unfixed: bool = typer.Option(False, "--retry-unfixed", help="Also retry findings earlier attempts gave up on."),
    workdir: Path = typer.Option(Path("scans")),
) -> None:
    """Continue an interrupted scan from its checkpoint (after the Tester): finish the fixes and publish."""
    from .orchestrator import CHECKPOINT, resume_scan

    root = workdir.resolve() / scan_id
    if not (root / CHECKPOINT).exists():
        typer.secho(f"No checkpoint in {root}: the scan stopped before its Tester finished. Start a new scan.", fg="red")
        raise typer.Exit(1)
    resume_scan(root, github_token=account_token(github_account) if github_account else None, retry_unfixed=retry_unfixed)


@app.command()
def demo(
    workdir: Path = typer.Option(Path("scans"), help="Where the scan folder is written."),
    github: str = typer.Option("", help="Replay against your copy of the demo app on GitHub and open a [Replay] PR there."),
    github_account: str = typer.Option("", help="gh account to clone, push and open the PR as."),
) -> None:
    """Offline demo: replay a scripted scan of the bundled demo app (real Docker and tests, no API key or cost)."""
    from .harness.guardrails import Budget
    from .orchestrator import run_scan
    from .replay import FakeLLM, demo_scripts, prepare_demo_repo

    repo_url = github or str(prepare_demo_repo(Path(__file__).resolve().parents[1] / "demo-app", workdir.resolve() / "_demo"))
    cfg = ScanConfig(repo_url=repo_url, open_pr=bool(github), workdir=workdir.resolve(), fix_retries=2,
                     github_token=account_token(github_account) if github_account else None)
    typer.secho("Replay mode: the agents' turns are scripted; everything else (Docker, tests, git) is real.", fg="yellow")
    ctx = run_scan(cfg, llm=FakeLLM(demo_scripts(), Budget(cfg.max_cost_usd)))
    (ctx.root / "REPLAY").write_text("This scan was a scripted replay (python -m proofpr demo).\n", encoding="utf-8")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Use 0.0.0.0 only behind HTTPS with PROOFPR_DASHBOARD_TOKEN set."),
    port: int = typer.Option(8765),
    workdir: Path = typer.Option(Path("scans")),
) -> None:
    """Run the dashboard, the scan queue and the GitHub webhook endpoint."""
    import uvicorn

    from .server.app import create_app

    if host != "127.0.0.1" and not os.environ.get("PROOFPR_DASHBOARD_TOKEN"):
        typer.secho("Refusing to listen beyond localhost without PROOFPR_DASHBOARD_TOKEN.", fg="red")
        raise typer.Exit(1)
    uvicorn.run(create_app(workdir), host=host, port=port)


@app.command()
def doctor() -> None:
    """Check that everything ProofPR needs is ready."""
    problems = doctor_checks()
    if problems:
        for p in problems:
            typer.secho(f"  x {p}", fg="red")
        raise typer.Exit(1)
    typer.secho("  All checks passed. Ready to scan.", fg="green")


def doctor_checks(via: str = "auto") -> list[str]:
    problems = []
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if via == "api" and not has_key:
        problems.append("ANTHROPIC_API_KEY is not set. Run: setx ANTHROPIC_API_KEY \"<your key>\" and open a new terminal.")
    if via == "cli" or (via == "auto" and not has_key):
        if not shutil.which("claude"):
            problems.append("No API key and no `claude` CLI on PATH. Install Claude Code or set ANTHROPIC_API_KEY.")
    try:
        import docker
        docker.from_env().ping()
    except Exception:
        problems.append("Docker is not running. Start Docker Desktop.")
    if not shutil.which("git"):
        problems.append("git is not installed.")
    if not shutil.which("gh"):
        problems.append("GitHub CLI (gh) is not installed.")
    elif subprocess.run(["gh", "auth", "status"], capture_output=True).returncode != 0:
        problems.append("GitHub CLI is not logged in. Run: gh auth login")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch().close()
    except Exception:
        problems.append("Playwright Chromium is missing. Run: python -m playwright install chromium")
    return problems
