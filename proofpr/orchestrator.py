"""The scan pipeline: connect, map, boot, hunt, prove, fix, verify, publish."""

from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

from . import agents, scoring, store
from .config import ScanConfig
from .context import Finding, ScanContext
from .explorer import error_signatures, explore
from .harness.guardrails import Budget, BudgetExceeded
from .harness.llm import LLM
from .harness.tools.proof import run_test, test_file
from .harness.trace import Trace
from .publisher import git, open_pr, pr_body
from .sandbox.docker import Sandbox

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def new_context(cfg: ScanConfig) -> ScanContext:
    scan_id = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    root = cfg.workdir / scan_id
    for sub in ("proofs", "evidence"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return ScanContext(
        scan_id=scan_id,
        cfg=cfg,
        root=root,
        repo_dir=root / "repo",
        proofs_dir=root / "proofs",
        evidence_dir=root / "evidence",
        trace=Trace(root / "trace.jsonl"),
    )


def clone(ctx: ScanContext) -> None:
    out = subprocess.run(
        ["git", "clone", "-q", "-c", "core.autocrlf=false", ctx.cfg.repo_url, str(ctx.repo_dir)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if out.returncode != 0:
        raise RuntimeError(f"git clone failed: {out.stderr.strip()}")
    ctx.default_branch = git(ctx.repo_dir, "rev-parse", "--abbrev-ref", "HEAD")
    ctx.commit_sha = git(ctx.repo_dir, "rev-parse", "HEAD")
    ctx.branch = f"proofpr/scan-{ctx.scan_id}"
    git(ctx.repo_dir, "checkout", "-q", "-b", ctx.branch)


def run_scan(cfg: ScanConfig, llm: LLM | None = None, fix: bool = True) -> ScanContext:
    started = time.time()
    ctx = new_context(cfg)
    log = ctx.trace.log
    budget = llm.budget if llm else Budget(cfg.max_cost_usd)
    llm = llm or LLM(budget, ctx.trace, effort=cfg.effort)
    status = "done"
    pr_url = None
    log(f"ProofPR scan {ctx.scan_id}")
    log(f"  repo: {cfg.repo_url}  |  spending cap: ${cfg.max_cost_usd:.2f}  |  folder: {ctx.root}")

    try:
        log("1/8 Connect: cloning the repo")
        clone(ctx)

        log("2/8 Map: reading the code")
        ctx.app_map = agents.run_mapper(ctx, llm)
        (ctx.root / "app_map.json").write_text(json.dumps(ctx.app_map, indent=2), encoding="utf-8")

        log("3/8 Boot: starting the app in a Docker sandbox")
        ctx.sandbox = Sandbox(ctx.scan_id, ctx.repo_dir, ctx.proofs_dir, ctx.evidence_dir, ctx.trace)
        ctx.sandbox.setup()
        ctx.sandbox.configure(
            port=_int(ctx.app_map.get("internal_port")),
            health_path=ctx.app_map.get("health_path"),
            env={k: str(v) for k, v in (ctx.app_map.get("env_vars") or {}).items() if k != "PORT"},
        )
        ok, build_log = ctx.sandbox.build()
        (ctx.evidence_dir / "build.log").write_text(build_log, encoding="utf-8")
        if not ok or not ctx.sandbox.fresh_app():
            ctx.notes.append("The app did not build or start in the sandbox, so no runtime checks ran.")
            raise RuntimeError("boot failed: see evidence/build.log and the app logs")
        log(f"  app is up at {ctx.sandbox.host_url}")

        log("4/8 Hunt: crawling the app in a headless browser")
        ctx.explorer = explore(ctx.sandbox.host_url, ctx.evidence_dir / "screenshots", tag="before")
        (ctx.root / "explorer.json").write_text(json.dumps(ctx.explorer, indent=2), encoding="utf-8")
        baseline_errors = error_signatures(ctx.explorer)

        log("5/8 Prove: the Tester looks for problems and proves each one")
        result = agents.run_tester(ctx, llm)
        if result.status != "done":
            ctx.notes.append(f"The Tester stopped early ({result.status}).")
        log(f"  {len(ctx.findings)} proven problems, {len(ctx.smoke_tests)} smoke tests")

        if fix and ctx.findings:
            log("6-7/8 Fix and verify")
            for finding in sorted(ctx.findings, key=lambda f: SEVERITY_ORDER.get(f.severity, 9)):
                fix_one(ctx, llm, finding, baseline_errors)
    except BudgetExceeded as e:
        status = "budget"
        ctx.notes.append(str(e))
        log(f"  stopped: {e}")
    except Exception as e:
        status = "error"
        ctx.notes.append(f"{type(e).__name__}: {e}")
        ctx.trace.write("scan_error", error=f"{type(e).__name__}: {e}")
        log(f"  stopped by an error: {type(e).__name__}: {e}")

    before = scoring.score(ctx.findings, after_fixes=False)
    after = scoring.score(ctx.findings, after_fixes=True)
    minutes = (time.time() - started) / 60
    body = pr_body(ctx, before, after, budget.spent_usd, minutes)
    if ctx.notes:
        body += "\n\n**Scan notes:**\n" + "\n".join(f"- {n}" for n in ctx.notes)
    (ctx.root / "report.md").write_text(body, encoding="utf-8")

    fixed = [f for f in ctx.findings if f.status == "fixed"]
    if cfg.open_pr and fixed:
        log("8/8 Publish: opening the pull request")
        try:
            pr_url = open_pr(ctx, f"ProofPR: fix {len(fixed)} proven problem{'s' if len(fixed) != 1 else ''}", body)
            log(f"  PR: {pr_url}")
        except Exception as e:
            ctx.notes.append(f"Could not open the PR: {e}")
            log(f"  could not open the PR: {e}")
    else:
        log("8/8 Publish: skipped (no fixes, or --no-pr)")

    (ctx.root / "findings.json").write_text(json.dumps([asdict(f) for f in ctx.findings], indent=2), encoding="utf-8")
    store.save(cfg.workdir / "proofpr.db", ctx, status=status, started=started, finished=time.time(),
               cost=budget.spent_usd, before=before["overall"], after=after["overall"], pr_url=pr_url)
    if ctx.sandbox and not cfg.keep_sandbox:
        ctx.sandbox.teardown()
    log(f"Score {before['overall']} -> {after['overall']}  |  cost ${budget.spent_usd:.2f}  |  {minutes:.1f} min  |  report: {ctx.root / 'report.md'}")
    return ctx


def fix_one(ctx: ScanContext, llm: LLM, finding: Finding, baseline_errors: set[str]) -> None:
    log = ctx.trace.log
    base = git(ctx.repo_dir, "rev-parse", "HEAD")
    feedback = ""
    for attempt in range(1, ctx.cfg.fix_retries + 1):
        finding.attempts = attempt
        log(f"  {finding.id} attempt {attempt}: fixing '{finding.title}'")
        result = agents.run_fixer(ctx, llm, finding, attempt, feedback)
        diff = git(ctx.repo_dir, "diff", "HEAD")
        untracked = git(ctx.repo_dir, "ls-files", "--others", "--exclude-standard")
        if not diff and not untracked:
            feedback = f"No change was made (the fixer ended with status {result.status}). {result.detail[:500]}"
            continue

        ok, report = mechanical_checks(ctx, finding, baseline_errors)
        if not ok:
            feedback = report
            log(f"    rejected by the harness checks")
            _reset(ctx, base)
            continue

        git(ctx.repo_dir, "add", "-A")
        full_diff = git(ctx.repo_dir, "diff", "--cached", "HEAD")
        accept, reason = agents.run_verifier(ctx, llm, finding, full_diff, report)
        if not accept:
            feedback = f"The Verifier rejected the fix: {reason}"
            log(f"    rejected by the Verifier: {reason[:160]}")
            _reset(ctx, base)
            continue

        finding.fix_summary = result.result if isinstance(result.result, str) else "See the diff."
        tests_dir = ctx.repo_dir / "proofpr-tests"
        tests_dir.mkdir(exist_ok=True)
        shutil.copy(ctx.proofs_dir / test_file(finding.proof_test), tests_dir / test_file(finding.proof_test))
        git(ctx.repo_dir, "add", "-A")
        message = (
            f"fix: {finding.title}\n\n{finding.fix_summary}\n\n"
            f"Proven by proofpr-tests/{test_file(finding.proof_test)} (failed before, passes after).\n"
            f"Found and fixed by ProofPR, finding {finding.id}."
        )
        git(ctx.repo_dir, "commit", "-q", "-m", message)
        finding.commit = git(ctx.repo_dir, "rev-parse", "HEAD")
        finding.status = "fixed"
        log(f"    fixed and verified ({finding.commit[:8]})")
        return

    finding.status = "unfixed"
    finding.last_feedback = feedback
    _reset(ctx, base)
    log(f"  {finding.id} not fixed after {ctx.cfg.fix_retries} attempts")


def mechanical_checks(ctx: ScanContext, finding: Finding, baseline_errors: set[str]) -> tuple[bool, str]:
    """Rebuild, rerun the proof twice, the smoke tests, earlier fixes' proofs, and the browser crawl."""
    sb = ctx.sandbox
    ok, build_log = sb.build()
    if not ok:
        return False, "The app no longer builds:\n" + build_log[-4000:]
    lines = []
    for run in (1, 2):
        verdict, output = run_test(ctx, finding.proof_test)
        if verdict != "passed":
            return False, f"The proof test still does not pass (run {run}: {verdict}):\n{output[-4000:]}"
        if run == 1:
            finding.fixed_output = output
    lines.append(f"- proof test `{finding.proof_test}` passes on two fresh builds")
    for smoke in ctx.smoke_tests:
        verdict, output = run_test(ctx, smoke)
        if verdict != "passed":
            return False, f"The fix breaks normal behaviour: smoke test `{smoke}` is {verdict}:\n{output[-4000:]}"
    lines.append(f"- all {len(ctx.smoke_tests)} smoke tests pass")
    for earlier in ctx.findings:
        if earlier.status == "fixed":
            verdict, output = run_test(ctx, earlier.proof_test)
            if verdict != "passed":
                return False, f"The fix undoes the earlier fix {earlier.id}: `{earlier.proof_test}` is {verdict}:\n{output[-3000:]}"
    lines.append("- earlier fixes still hold")
    if not sb.fresh_app():
        return False, "The app does not start after the fix."
    crawl = explore(sb.host_url, ctx.evidence_dir / "screenshots", tag=f"after-{finding.id}")
    new_errors = error_signatures(crawl) - baseline_errors
    if new_errors:
        return False, "The browser crawl shows new errors after the fix:\n" + "\n".join(sorted(new_errors))
    lines.append("- the browser crawl shows no new errors")
    return True, "\n".join(lines)


def _reset(ctx: ScanContext, base: str) -> None:
    """Throw away a rejected attempt and rebuild, so the next agent sees the last good state."""
    git(ctx.repo_dir, "reset", "-q", "--hard", base)
    git(ctx.repo_dir, "clean", "-q", "-fd")
    if ctx.sandbox is not None:
        ctx.sandbox.build()


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
