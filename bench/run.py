"""Seeded-bug benchmark.

    python -m bench.run validate [--apps a,b]     no API key: every planted bug really exists,
                                                  and what the deterministic checks catch on their own
    python -m bench.run scan [--apps a,b] [--max-cost 5] [--effort high]
                                                  full ProofPR scans, scored against ground truth

Scan mode measures recall (planted bugs found), the oracle fix rate (our own truth tests
pass after ProofPR's fixes, so a fix only counts when it really works), unmatched findings
(to review for false positives), cost and time.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from proofpr.analysis import analyze, static_map  # noqa: E402
from proofpr.config import ScanConfig  # noqa: E402
from proofpr.explorer import explore  # noqa: E402
from proofpr.harness.tools.proof import run_test  # noqa: E402
from proofpr.orchestrator import clone, new_context, run_scan  # noqa: E402
from proofpr.packs import Probe, default_packs  # noqa: E402
from proofpr.sandbox.docker import Sandbox  # noqa: E402

BENCH = Path(__file__).resolve().parent
APPS = json.loads((BENCH / "apps.json").read_text(encoding="utf-8"))
WORK = ROOT / "scans" / "bench"


def prepare(name: str) -> Path:
    """Copy the app into a fresh git repo, so every run starts from the same commit."""
    src = ROOT / APPS[name]["path"]
    dst = WORK / "repos" / f"{name}-{int(time.time())}"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("node_modules", ".git"))
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=bench", "-c", "user.email=bench@example.com", "commit", "-q", "-m", "init"]):
        subprocess.run(cmd, cwd=dst, check=True, capture_output=True)
    return dst


def run_truth(ctx, name: str) -> dict[str, str]:
    """Run every truth test of an app in ctx's sandbox. Returns {test file: verdict}."""
    results = {}
    for bug in APPS[name]["bugs"]:
        src = BENCH / "truth" / name / bug["test"]
        alias = "truth_" + bug["test"][len("test_"):-3]
        shutil.copy(src, ctx.proofs_dir / f"test_{alias}.py")
        try:
            verdict, output = run_test(ctx, alias)
        except Exception as e:
            verdict, output = "error", str(e)
        results[bug["test"]] = verdict
        (ctx.evidence_dir / f"truth-{alias}.log").write_text(output, encoding="utf-8")
    return results


def validate(name: str) -> dict:
    started = time.time()
    repo = prepare(name)
    ctx = new_context(ScanConfig(repo_url=str(repo), workdir=WORK / "scans", open_pr=False))
    clone(ctx)
    ctx.facts = analyze(ctx.repo_dir)
    ctx.packs = default_packs()
    advisories = sorted({a.check for p in ctx.packs for a in p.advisories(ctx.facts)})
    app_map = static_map(ctx.facts)
    sb = ctx.sandbox = Sandbox(ctx.scan_id, ctx.repo_dir, ctx.proofs_dir, ctx.evidence_dir, ctx.trace)
    out = {"app": name, "framework": ctx.facts.framework, "advisories_found": advisories,
           "advisories_expected": APPS[name]["advisories"]}
    try:
        sb.setup()
        sb.configure(app_map["internal_port"], app_map["health_path"], app_map["env_vars"], facts=ctx.facts)
        ok, log = sb.build()
        out["boots"] = ok and sb.fresh_app()
        if not out["boots"]:
            out["boot_log"] = (log if not ok else sb.logs(60))[-3000:]
            return out
        ctx.explorer = explore(sb.host_url, ctx.evidence_dir / "shots")
        hints = [h for p in ctx.packs for h in p.hints(ctx.facts, Probe(sb.host_url, ctx.explorer, http=__import__("httpx").request))]
        out["hints"] = sorted({h.check for h in hints})
        truth = run_truth(ctx, name)
        out["bugs_present"] = {t: v == "failed" for t, v in truth.items()}
        out["truth_verdicts"] = truth
        out["hinted_bugs"] = [b["check"] for b in APPS[name]["bugs"] if b["check"] in out["hints"]]
    finally:
        sb.teardown()
        out["seconds"] = round(time.time() - started, 1)
    return out


def scan(name: str, max_cost: float, effort: str, verifier: bool = True) -> dict:
    repo = prepare(name)
    cfg = ScanConfig(repo_url=str(repo), workdir=WORK / "scans", open_pr=False, keep_sandbox=True,
                     max_cost_usd=max_cost, effort=effort, use_verifier=verifier)
    ctx = run_scan(cfg)
    bugs = APPS[name]["bugs"]
    detected, matched = {}, set()
    for bug in bugs:
        names = {bug["check"], *bug.get("alias", [])}
        hit = next((f for f in ctx.findings if f.check in names and f.id not in matched), None)
        if hit:
            matched.add(hit.id)
        detected[bug["test"]] = hit.id if hit else None
    oracle = {}
    if ctx.sandbox:
        try:
            ctx.sandbox.build()
            oracle = run_truth(ctx, name)
        finally:
            ctx.sandbox.teardown()
    saved = json.loads((ctx.root / "findings.json").read_text(encoding="utf-8"))
    cost = sum(json.loads(line).get("cost_usd", 0) for line in (ctx.root / "trace.jsonl").read_text(encoding="utf-8").splitlines())
    return {
        "app": name,
        "scan_id": ctx.scan_id,
        "planted": len(bugs),
        "detected": detected,
        "really_fixed": {t: v == "passed" for t, v in oracle.items()},
        "claimed_fixed": [f.id for f in ctx.findings if f.status == "fixed"],
        "unmatched_findings": [{"id": f.id, "check": f.check, "title": f.title} for f in ctx.findings
                               if f.id not in matched and f.check not in APPS[name].get("known_real", [])],
        "advisories_found": sorted({a["check"] for a in saved["advisories"]}),
        "advisories_expected": APPS[name]["advisories"],
        "score_before": saved["score_before"]["overall"],
        "score_after": saved["score_after"]["overall"],
        "cost_usd": round(cost, 3),
        "notes": ctx.notes,
    }


def summarize(mode: str, rows: list[dict]) -> str:
    lines = [f"# Benchmark ({mode}) — {time.strftime('%Y-%m-%d %H:%M')}", ""]
    if mode == "validate":
        lines += ["| App | Boots | Planted bugs present | Bugs with a deterministic lead | Advisories found | Seconds |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for r in rows:
            present = r.get("bugs_present", {})
            lines.append(f"| {r['app']} | {'yes' if r.get('boots') else 'NO'} | {sum(present.values())}/{len(present)} | "
                         f"{len(r.get('hinted_bugs', []))}/{len(APPS[r['app']]['bugs'])} | {', '.join(r['advisories_found']) or '-'} | {r['seconds']} |")
    else:
        planted = sum(r["planted"] for r in rows)
        found = sum(1 for r in rows for v in r["detected"].values() if v)
        fixed = sum(1 for r in rows for v in r["really_fixed"].values() if v)
        lines += [f"**Recall {found}/{planted}** · **really fixed {fixed}/{found or 1}** (checked by independent truth tests) · "
                  f"cost ${sum(r['cost_usd'] for r in rows):.2f}", "",
                  "| App | Found | Really fixed | Unmatched findings (review) | Score | Cost |", "| --- | --- | --- | --- | --- | --- |"]
        for r in rows:
            f = sum(1 for v in r["detected"].values() if v)
            x = sum(1 for v in r["really_fixed"].values() if v)
            um = ", ".join(u["check"] for u in r["unmatched_findings"]) or "-"
            lines.append(f"| {r['app']} | {f}/{r['planted']} | {x} | {um} | {r['score_before']} → {r['score_after']} | ${r['cost_usd']:.2f} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["validate", "scan"])
    ap.add_argument("--apps", default=",".join(APPS))
    ap.add_argument("--max-cost", type=float, default=5.0)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--no-verifier", action="store_true", help="Ablation: skip the Verifier agent.")
    args = ap.parse_args()
    rows = []
    for name in args.apps.split(","):
        print(f"== {name}", flush=True)
        row = validate(name) if args.mode == "validate" else scan(name, args.max_cost, args.effort, not args.no_verifier)
        print(json.dumps(row, indent=2, default=str), flush=True)
        rows.append(row)
    out = BENCH / "results"
    out.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (out / f"{stamp}-{args.mode}.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    md = summarize(args.mode, rows)
    (out / f"{stamp}-{args.mode}.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
