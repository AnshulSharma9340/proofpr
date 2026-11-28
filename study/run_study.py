"""Run the 100-repo study: ProofPR in study mode on every repo in study/repos.csv.

    python -m study.run_study --per-scan-cost 3 --total-budget 250 [--fix] [--limit 10]

Study mode never opens PRs and never touches live sites: every app runs only inside the
local sandbox. Results are written per repo, so an interrupted run resumes where it stopped.
Spending real money needs the owner's go-ahead: agree the total budget before running.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from proofpr.config import ScanConfig  # noqa: E402
from proofpr.orchestrator import run_scan  # noqa: E402

STUDY = Path(__file__).resolve().parent
RESULTS = STUDY / "results"


def slug(full_name: str) -> str:
    return full_name.replace("/", "__")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repos", type=Path, default=STUDY / "repos.csv")
    ap.add_argument("--per-scan-cost", type=float, default=3.0)
    ap.add_argument("--total-budget", type=float, required=True, help="Stop once the study has spent this many USD.")
    ap.add_argument("--fix", action="store_true", help="Also attempt fixes locally (no PRs) to measure the fix rate.")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--effort", default="high")
    args = ap.parse_args()

    RESULTS.mkdir(exist_ok=True)
    repos = list(csv.DictReader(args.repos.open(encoding="utf-8")))
    if args.limit:
        repos = repos[: args.limit]
    spent = sum(json.loads(p.read_text(encoding="utf-8")).get("cost_usd", 0) for p in RESULTS.glob("*.json"))
    for i, repo in enumerate(repos, 1):
        out = RESULTS / f"{slug(repo['full_name'])}.json"
        if out.exists():
            continue
        if spent >= args.total_budget:
            print(f"Total budget reached (${spent:.2f}). Stopping; rerun with a higher --total-budget to continue.")
            break
        cap = min(args.per_scan_cost, args.total_budget - spent)
        print(f"[{i}/{len(repos)}] {repo['full_name']}  (spent so far ${spent:.2f})", flush=True)
        started = time.time()
        cfg = ScanConfig(repo_url=repo["url"], max_cost_usd=cap, effort=args.effort, open_pr=False,
                         workdir=ROOT / "scans" / "study")
        try:
            ctx = run_scan(cfg, fix=args.fix)
            saved = json.loads((ctx.root / "findings.json").read_text(encoding="utf-8"))
            cost = sum(json.loads(line).get("cost_usd", 0)
                       for line in (ctx.root / "trace.jsonl").read_text(encoding="utf-8").splitlines())
            record = {
                "repo": repo["full_name"], "marker": repo.get("marker"), "scan_id": ctx.scan_id,
                "booted": ctx.sandbox is not None and not any("did not build or start" in n for n in ctx.notes),
                "framework": getattr(ctx.facts, "framework", None),
                "findings": saved["findings"], "advisories": saved["advisories"],
                "hints": len(saved["hints"]), "score_before": saved["score_before"], "score_after": saved["score_after"],
                "cost_usd": round(cost, 4), "minutes": round((time.time() - started) / 60, 2), "notes": ctx.notes,
            }
        except Exception as e:  # one broken repo must not stop the study
            record = {"repo": repo["full_name"], "error": f"{type(e).__name__}: {e}", "cost_usd": 0,
                      "minutes": round((time.time() - started) / 60, 2)}
        out.write_text(json.dumps(record, indent=2), encoding="utf-8")
        spent += record.get("cost_usd", 0)
    print(f"Done. Total spent: ${spent:.2f}. Next: label findings in study/labels.csv, then python -m study.metrics")


if __name__ == "__main__":
    main()
