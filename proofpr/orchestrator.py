"""The scan pipeline: connect, map, boot, hunt, prove, fix, verify, publish."""

from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

import httpx

from . import agents, scoring, store
from .analysis import analyze, fake_env_value, static_map
from .config import ScanConfig
from .packs import Advisory, Probe, default_packs
from .context import Finding, ScanContext
from .explorer import error_signatures, explore
from .harness.guardrails import Budget, BudgetExceeded
from .harness.llm import LLM
from .harness.tools import ToolError
from .harness.tools.proof import run_test, test_file
from .harness.trace import Trace
from .publisher import git, open_pr, pr_body
from .sandbox.docker import Sandbox

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

PROOF_TESTS_README = """# ProofPR proof tests

Each test here proved a real bug in this app (it failed before the fix) and passes now.
Keep them: they stop the same bugs from silently coming back.

Run them against your app running locally:

    pip install pytest httpx
    BASE_URL=http://localhost:3000 pytest proofpr-tests

A test may start with `# proofpr: ...` lines: the conditions ProofPR used to reproduce the
bug (for example `replicas=2` means two copies of the app behind a load balancer).
"""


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
    from .publisher import SAFE_GIT, auth_header
    token = ctx.cfg.github_token if "github.com" in ctx.cfg.repo_url else None
    out = subprocess.run(
        ["git", *SAFE_GIT, *(auth_header(token) if token else []),
         "clone", "-q", "-c", "core.autocrlf=false", ctx.cfg.repo_url, str(ctx.repo_dir)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if out.returncode != 0:
        err = out.stderr.strip()
        if token:
            err = err.replace(token, "***")
        raise RuntimeError(f"git clone failed: {err}")
    ctx.default_branch = git(ctx.repo_dir, "rev-parse", "--abbrev-ref", "HEAD")
    ctx.commit_sha = git(ctx.repo_dir, "rev-parse", "HEAD")
    ctx.branch = f"proofpr/scan-{ctx.scan_id}"
    git(ctx.repo_dir, "checkout", "-q", "-b", ctx.branch)


def make_llm(cfg: ScanConfig, budget: Budget, ctx: ScanContext):
    """The model backend: the Anthropic API with a key, or the Claude Code CLI bridge."""
    import os
    via = cfg.via
    if via == "auto":
        via = "api" if (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")) else "cli"
    if via == "cli":
        from .harness.cli_bridge import ClaudeCliLLM
        return ClaudeCliLLM(budget, ctx.trace, effort=cfg.effort, workdir=ctx.root / "cli")
    return LLM(budget, ctx.trace, effort=cfg.effort)


def run_scan(cfg: ScanConfig, llm: LLM | None = None, fix: bool = True) -> ScanContext:
    started = time.time()
    ctx = new_context(cfg)
    log = ctx.trace.log
    budget = llm.budget if llm else Budget(cfg.max_cost_usd)
    llm = llm or make_llm(cfg, budget, ctx)
    if llm.__class__.__name__ == "ClaudeCliLLM":
        log("  model: Claude Code CLI bridge (claude -p, no built-in tools)")
    status = "done"
    pr_url = None
    log(f"ProofPR scan {ctx.scan_id}")
    log(f"  repo: {cfg.repo_url}  |  spending cap: ${cfg.max_cost_usd:.2f}  |  folder: {ctx.root}")

    try:
        log("1/8 Connect: cloning the repo")
        clone(ctx)
        ctx.facts = analyze(ctx.repo_dir)
        ctx.packs = select_packs(cfg)
        for pack in ctx.packs:
            ctx.advisories += pack.advisories(ctx.facts)
        log(f"  {ctx.facts.framework} app, {len(ctx.facts.routes)} routes, {len(ctx.facts.env_vars)} env vars, "
            f"{len(ctx.advisories)} configuration findings")

        log("2/8 Map: reading the code")
        base_map = static_map(ctx.facts)
        ctx.app_map = merge_maps(base_map, agents.run_mapper(ctx, llm, base_map))
        for key in ctx.facts.repo_env:  # the repo's own committed .env values win
            ctx.app_map["env_vars"].pop(key, None)
        (ctx.root / "app_map.json").write_text(json.dumps(ctx.app_map, indent=2), encoding="utf-8")

        log("3/8 Boot: starting the app in a Docker sandbox")
        ctx.sandbox = Sandbox(ctx.scan_id, ctx.repo_dir, ctx.proofs_dir, ctx.evidence_dir, ctx.trace)
        ctx.sandbox.setup()
        ctx.sandbox.configure(
            port=_int(ctx.app_map.get("internal_port")),
            health_path=ctx.app_map.get("health_path"),
            env={k: str(v) for k, v in (ctx.app_map.get("env_vars") or {}).items() if k != "PORT"},
            facts=ctx.facts,
        )
        ok, build_log = ctx.sandbox.build()
        (ctx.evidence_dir / "build.log").write_text(build_log, encoding="utf-8")
        if not ok or not ctx.sandbox.fresh_app():
            ctx.advisories.append(boot_failure(build_log if not ok else ctx.sandbox.logs(80)))
            ctx.notes.append("The app did not build or start in the sandbox, so no runtime checks ran.")
            raise RuntimeError("boot failed: see evidence/build.log and the app logs")
        log(f"  app is up at {ctx.sandbox.host_url}")

        log("4/8 Hunt: crawling the app in a headless browser")
        ctx.explorer = explore(ctx.sandbox.host_url, ctx.evidence_dir / "screenshots", tag="before")
        (ctx.root / "explorer.json").write_text(json.dumps(ctx.explorer, indent=2), encoding="utf-8")
        baseline_errors = error_signatures(ctx.explorer)
        probe = Probe(base_url=ctx.sandbox.host_url, explorer=ctx.explorer, http=httpx.request)
        for pack in ctx.packs:
            ctx.hints += pack.hints(ctx.facts, probe)
        log(f"  {len(ctx.hints)} leads for the Tester")

        log("5/8 Prove: the Tester looks for problems and proves each one")
        result = agents.run_tester(ctx, llm)
        if result.status != "done":
            ctx.notes.append(f"The Tester stopped early ({result.status}).")
        log(f"  {len(ctx.findings)} proven problems, {len(ctx.smoke_tests)} smoke tests")
        save_checkpoint(ctx, "proven")

        if fix and ctx.findings:
            fix_all(ctx, llm, baseline_errors)
    except BudgetExceeded as e:
        status = "budget"
        ctx.notes.append(str(e))
        log(f"  stopped: {e}")
    except Exception as e:
        status = "error"
        ctx.notes.append(f"{type(e).__name__}: {e}")
        ctx.trace.write("scan_error", error=f"{type(e).__name__}: {e}")
        log(f"  stopped by an error: {type(e).__name__}: {e}")
    return finish_scan(ctx, llm, budget, started, status)


def fix_all(ctx: ScanContext, llm, baseline_errors: set[str]) -> None:
    """Fix every finding still marked proven, most severe first, checkpointing after each."""
    log = ctx.trace.log
    log("6-7/8 Fix and verify")
    for finding in sorted(ctx.findings, key=lambda f: SEVERITY_ORDER.get(f.severity, 9)):
        if finding.status != "proven":
            continue
        try:
            fix_one(ctx, llm, finding, baseline_errors)
        except BudgetExceeded:
            raise
        except Exception as e:  # one broken fix must not stop the others
            finding.status = "unfixed"
            finding.last_feedback = f"harness error: {type(e).__name__}: {e}"
            ctx.trace.write("fix_error", finding=finding.id, error=finding.last_feedback)
            log(f"  {finding.id} skipped after a harness error: {type(e).__name__}: {e}")
            try:
                _reset(ctx, git(ctx.repo_dir, "rev-parse", "HEAD"))
            except Exception:
                pass
        save_checkpoint(ctx, "fixing")


CHECKPOINT = "checkpoint.json"


def save_checkpoint(ctx: ScanContext, stage: str) -> None:
    """Everything needed to resume the scan after the Tester: the expensive part is never redone."""
    cfg = {k: v for k, v in asdict(ctx.cfg).items() if k not in ("github_token", "workdir")}
    data = {
        "stage": stage, "scan_id": ctx.scan_id, "cfg": cfg, "app_map": ctx.app_map,
        "findings": [asdict(f) for f in ctx.findings], "smoke_tests": ctx.smoke_tests,
        "hints": [asdict(h) for h in ctx.hints], "advisories": [asdict(a) for a in ctx.advisories],
        "branch": ctx.branch, "default_branch": ctx.default_branch, "commit_sha": ctx.commit_sha, "notes": ctx.notes,
    }
    (ctx.root / CHECKPOINT).write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def resume_scan(root: Path, llm=None, github_token: str | None = None, fix: bool = True,
                retry_unfixed: bool = False) -> ScanContext:
    """Continue a scan from its checkpoint: rebuild the sandbox and fix the findings still pending
    (and, with retry_unfixed, the ones earlier attempts gave up on)."""
    from .packs import Hint
    started = time.time()
    data = json.loads((root / CHECKPOINT).read_text(encoding="utf-8"))
    cfg = ScanConfig(**{**data["cfg"], "workdir": root.parent, "github_token": github_token})
    ctx = ScanContext(scan_id=data["scan_id"], cfg=cfg, root=root, repo_dir=root / "repo", proofs_dir=root / "proofs",
                      evidence_dir=root / "evidence", trace=Trace(root / "trace.jsonl"))
    ctx.app_map, ctx.smoke_tests, ctx.notes = data["app_map"], data["smoke_tests"], data["notes"]
    ctx.findings = [Finding(**f) for f in data["findings"]]
    if retry_unfixed:
        for f in ctx.findings:
            if f.status == "unfixed":
                f.status, f.attempts = "proven", 0
    ctx.hints = [Hint(**h) for h in data["hints"]]
    ctx.advisories = [Advisory(**a) for a in data["advisories"]]
    ctx.branch, ctx.default_branch, ctx.commit_sha = data["branch"], data["default_branch"], data["commit_sha"]
    budget = llm.budget if llm else Budget(cfg.max_cost_usd)
    llm = llm or make_llm(cfg, budget, ctx)
    log = ctx.trace.log
    status = "done"
    pending = [f.id for f in ctx.findings if f.status == "proven"]
    log(f"Resuming scan {ctx.scan_id} from '{data['stage']}': {len(pending)} findings left to fix")
    try:
        git(ctx.repo_dir, "checkout", "-q", ctx.branch)
        git(ctx.repo_dir, "reset", "-q", "--hard", "HEAD")
        git(ctx.repo_dir, "clean", "-q", "-fdx")
        ctx.facts = analyze(ctx.repo_dir)
        ctx.packs = select_packs(cfg)
        ctx.explorer = json.loads((root / "explorer.json").read_text(encoding="utf-8")) if (root / "explorer.json").exists() else {}
        ctx.sandbox = Sandbox(ctx.scan_id, ctx.repo_dir, ctx.proofs_dir, ctx.evidence_dir, ctx.trace)
        ctx.sandbox.teardown()  # leftovers of the interrupted run
        ctx.sandbox = Sandbox(ctx.scan_id, ctx.repo_dir, ctx.proofs_dir, ctx.evidence_dir, ctx.trace)
        ctx.sandbox.setup()
        ctx.sandbox.configure(
            port=_int(ctx.app_map.get("internal_port")), health_path=ctx.app_map.get("health_path"),
            env={k: str(v) for k, v in (ctx.app_map.get("env_vars") or {}).items() if k != "PORT"}, facts=ctx.facts,
        )
        ok, build_log = ctx.sandbox.build()
        if not ok or not ctx.sandbox.fresh_app():
            raise RuntimeError("the app no longer builds or starts on the scan branch")
        if fix and pending:
            fix_all(ctx, llm, error_signatures(ctx.explorer))
    except BudgetExceeded as e:
        status = "budget"
        ctx.notes.append(str(e))
        log(f"  stopped: {e}")
    except Exception as e:
        status = "error"
        ctx.notes.append(f"{type(e).__name__}: {e}")
        ctx.trace.write("scan_error", error=f"{type(e).__name__}: {e}")
        log(f"  stopped by an error: {type(e).__name__}: {e}")
    return finish_scan(ctx, llm, budget, started, status)


def scan_cost(ctx: ScanContext, budget: Budget) -> float:
    """Total model cost of the scan across every run (a resume appends to the same trace)."""
    try:
        lines = (ctx.root / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        return sum(json.loads(line).get("cost_usd", 0) for line in lines if '"model_call"' in line)
    except (OSError, json.JSONDecodeError):
        return budget.spent_usd


def finish_scan(ctx: ScanContext, llm, budget: Budget, started: float, status: str) -> ScanContext:
    """Score, report, publish, store, tear down."""
    cfg = ctx.cfg
    log = ctx.trace.log
    pr_url = None
    pack_names = [p.name for p in ctx.packs] or ["security", "api", "ops"]
    before = scoring.score(ctx.findings, ctx.advisories, pack_names, after_fixes=False)
    after = scoring.score(ctx.findings, ctx.advisories, pack_names, after_fixes=True)
    minutes = (time.time() - started) / 60
    total_cost = scan_cost(ctx, budget)
    body = pr_body(ctx, before, after, total_cost, minutes)
    if ctx.notes:
        body += "\n\n**Scan notes:**\n" + "\n".join(f"- {n}" for n in ctx.notes)
    (ctx.root / "report.md").write_text(body, encoding="utf-8")

    fixed = [f for f in ctx.findings if f.status == "fixed"]
    if cfg.open_pr and fixed:
        log("8/8 Publish: opening the pull request")
        try:
            replay = getattr(llm, "scripts", None) is not None
            title = f"{'[Replay] ' if replay else ''}ProofPR: fix {len(fixed)} proven problem{'s' if len(fixed) != 1 else ''}"
            if replay:
                body = ("> **Scripted replay** (`python -m proofpr demo`): the agents' turns were pre-written to test "
                        "the pipeline; the sandbox, tests, fixes and git operations were real.\n\n" + body)
            pr_url = open_pr(ctx, title, body)
            log(f"  PR: {pr_url}")
        except Exception as e:
            ctx.notes.append(f"Could not open the PR: {e}")
            log(f"  could not open the PR: {e}")
    else:
        log("8/8 Publish: skipped (no fixes, or --no-pr)")

    (ctx.root / "findings.json").write_text(json.dumps({
        "findings": [asdict(f) for f in ctx.findings],
        "advisories": [asdict(a) for a in ctx.advisories],
        "hints": [asdict(h) for h in ctx.hints],
        "score_before": before,
        "score_after": after,
    }, indent=2), encoding="utf-8")
    store.save(cfg.workdir / "proofpr.db", ctx, status=status, started=started, finished=time.time(),
               cost=total_cost, before=before["overall"], after=after["overall"], pr_url=pr_url)
    if ctx.findings and ctx.branch:  # lets `proofpr resume --retry-unfixed` revisit a finished scan
        save_checkpoint(ctx, "finished")
    if ctx.sandbox and not cfg.keep_sandbox:
        ctx.sandbox.teardown()
    log(f"Score {before['overall']} -> {after['overall']}  |  cost ${total_cost:.2f}  |  {minutes:.1f} min  |  report: {ctx.root / 'report.md'}")
    return ctx


def fix_one(ctx: ScanContext, llm: LLM, finding: Finding, baseline_errors: set[str]) -> None:
    log = ctx.trace.log
    base = git(ctx.repo_dir, "rev-parse", "HEAD")
    feedback = ""
    for attempt in range(1, ctx.cfg.fix_retries + 1):
        finding.attempts = attempt
        log(f"  {finding.id} attempt {attempt}: fixing '{finding.title}'")
        result = agents.run_fixer(ctx, llm, finding, attempt, feedback)
        # Files git ignores would never reach the PR, so the fix must work without them.
        dropped = [p for p in git(ctx.repo_dir, "clean", "-ndX").replace("Would remove ", "").split("\n")
                   if p and p != ".proofpr.Dockerfile"]
        git(ctx.repo_dir, "clean", "-qfdX")
        diff = git(ctx.repo_dir, "diff", "--no-ext-diff", "HEAD")
        untracked = git(ctx.repo_dir, "ls-files", "--others", "--exclude-standard")
        if not diff and not untracked:
            feedback = f"No change was made (the fixer ended with status {result.status}). {result.detail[:500]}"
            continue

        ok, report = mechanical_checks(ctx, finding, baseline_errors)
        if dropped:
            report += f"\n(Ignored files were removed before testing, because they would not be in the PR: {', '.join(dropped[:10])})"
        if not ok:
            feedback = report
            log(f"    rejected by the harness checks")
            _reset(ctx, base)
            continue

        git(ctx.repo_dir, "add", "-A")
        full_diff = git(ctx.repo_dir, "diff", "--no-ext-diff", "--cached", "HEAD")
        if ctx.cfg.use_verifier:
            accept, reason = agents.run_verifier(ctx, llm, finding, full_diff, report)
        else:  # ablation: trust the harness checks alone
            accept, reason = True, "verifier disabled (ablation)"
        if not accept:
            feedback = f"The Verifier rejected the fix: {reason}"
            log(f"    rejected by the Verifier: {reason[:160]}")
            _reset(ctx, base)
            continue

        finding.fix_summary = result.result if isinstance(result.result, str) else "See the diff."
        changed = git(ctx.repo_dir, "diff", "--no-ext-diff", "--cached", "--name-only", "HEAD").split("\n")
        if "package.json" in changed and (ctx.repo_dir / "package-lock.json").exists():
            code, out = ctx.sandbox.refresh_lockfile()
            if code != 0:
                ctx.notes.append(f"{finding.id}: package-lock.json could not be refreshed; run `npm install` before merging.")
        tests_dir = ctx.repo_dir / "proofpr-tests"
        tests_dir.mkdir(exist_ok=True)
        readme = tests_dir / "README.md"
        if not readme.exists():
            readme.write_text(PROOF_TESTS_README, encoding="utf-8")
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
    try:
        return _mechanical_checks(ctx, finding, baseline_errors)
    except ToolError as e:  # e.g. the fixed app no longer starts: feedback for the next attempt
        return False, f"The app could not be tested after the fix: {e}\n{ctx.sandbox.logs(60)[-3000:]}"


def _mechanical_checks(ctx: ScanContext, finding: Finding, baseline_errors: set[str]) -> tuple[bool, str]:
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


def select_packs(cfg: ScanConfig):
    packs = default_packs()
    if cfg.packs:
        packs = [p for p in packs if p.name in cfg.packs]
    return packs


def merge_maps(base: dict, llm_map: dict) -> dict:
    """The Mapper's answers win; static analysis fills the gaps (and supplies fake env values)."""
    merged = dict(base)
    for key, value in (llm_map or {}).items():
        if value not in (None, "", [], {}):
            merged[key] = value
    env = dict(base.get("env_vars") or {})
    llm_env = (llm_map or {}).get("env_vars") or {}
    if isinstance(llm_env, dict):
        env.update({k: str(v) for k, v in llm_env.items() if v not in (None, "")})
    elif isinstance(llm_env, list):
        env.update({k: fake_env_value(k) for k in llm_env if isinstance(k, str) and k not in env})
    merged["env_vars"] = env
    merged["source"] = "mapper agent + static analysis" if llm_map else "static analysis (mapper unavailable)"
    return merged


def boot_failure(log_tail: str) -> Advisory:
    return Advisory(
        "boot_failure", "ops", "The app does not start from a clean checkout", "high", "build / start",
        "A fresh copy of this repository could not be built and started. New deployments or teammates will hit the same wall.",
        log_tail.strip()[-1500:] or "no output",
        "Make `npm install && npm run build && npm start` (or the Dockerfile) work from a clean clone; document required env vars.",
    )


def _reset(ctx: ScanContext, base: str) -> None:
    """Throw away a rejected attempt and rebuild, so the next agent sees the last good state."""
    git(ctx.repo_dir, "reset", "-q", "--hard", base)
    git(ctx.repo_dir, "clean", "-q", "-fdx")  # ignored files too; build() regenerates .proofpr.Dockerfile
    if ctx.sandbox is not None:
        ctx.sandbox.build()


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
