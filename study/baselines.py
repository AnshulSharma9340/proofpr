"""Baselines for the comparison table: what you get without ProofPR's runtime proof.

    python -m study.baselines static --repos study/repos.csv      Semgrep + Gitleaks (no model, no cost)
    python -m study.baselines static --apps                       same, on the seeded benchmark apps
    python -m study.baselines llm --apps --max-cost 2             an LLM code reviewer with no runtime proof

Static tools run in their official Docker images against a local clone (read-only mount).
The LLM baseline reads the code with the same file tools as ProofPR's agents but cannot run
anything, so every finding is a claim, not a proof. Results go to study/baselines/.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import docker
from docker.types import Mount

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SEMGREP = "semgrep/semgrep:1.100.0"
GITLEAKS = "zricethezav/gitleaks:v8.24.0"
OUT = Path(__file__).resolve().parent / "baselines"
BENCH_APPS = json.loads((ROOT / "bench" / "apps.json").read_text(encoding="utf-8"))


def _run(client, image: str, command: list[str], repo: Path, out_dir: Path | None = None) -> tuple[int, str]:
    mounts = [Mount(target="/src", source=str(repo), type="bind", read_only=True)]
    if out_dir is not None:
        mounts.append(Mount(target="/out", source=str(out_dir), type="bind", read_only=False))
    c = client.containers.run(image, command, detach=True, network_mode="bridge", mounts=mounts,
                              mem_limit="2g", working_dir="/src")
    try:
        code = c.wait(timeout=900).get("StatusCode", 1)
        return code, c.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")
    finally:
        c.remove(force=True)


def static_scan(repo: Path, client) -> dict:
    code, out = _run(client, SEMGREP, ["semgrep", "scan", "--config", "p/javascript", "--config", "p/secrets",
                                       "--json", "--quiet", "--metrics=off", "/src"], repo)
    try:
        semgrep = [{"rule": r["check_id"], "path": r["path"].replace("/src/", ""), "line": r["start"]["line"],
                    "severity": r["extra"].get("severity")} for r in json.loads(out).get("results", [])]
    except (json.JSONDecodeError, KeyError):
        semgrep = [{"error": out[-500:]}]
    out_dir = Path(tempfile.mkdtemp(prefix="proofpr-gitleaks-"))
    code, _ = _run(client, GITLEAKS, ["detect", "--no-git", "--source", "/src", "--report-format", "json",
                                      "--report-path", "/out/gitleaks.json", "--exit-code", "0"], repo, out_dir)
    report = out_dir / "gitleaks.json"
    try:
        gitleaks = [{"rule": r["RuleID"], "path": r["File"].replace("/src/", ""), "line": r["StartLine"]}
                    for r in json.loads(report.read_text(encoding="utf-8") or "[]")]
    except (OSError, json.JSONDecodeError, KeyError) as e:
        gitleaks = [{"error": f"no gitleaks report ({type(e).__name__})"}]
    return {"semgrep": semgrep, "gitleaks": gitleaks, "images": [SEMGREP, GITLEAKS]}


def llm_review(repo: Path, max_cost: float) -> dict:
    """An LLM reviewer with read-only file tools and no way to run the app."""
    from proofpr.harness.guardrails import Budget
    from proofpr.harness.llm import LLM
    from proofpr.harness.loop import Agent
    from proofpr.harness.tools import Tool, obj
    from proofpr.harness.tools.files import file_tools
    from proofpr.harness.trace import Trace

    import os
    trace = Trace(repo.parent / f"{repo.name}-llm-baseline.jsonl")
    budget = Budget(max_cost)
    findings: list[dict] = []
    if os.environ.get("ANTHROPIC_API_KEY"):
        llm = LLM(budget, trace)
    else:  # same model through the Claude Code CLI bridge
        from proofpr.harness.cli_bridge import ClaudeCliLLM
        llm = ClaudeCliLLM(budget, trace, effort="high", workdir=repo.parent / "cli")
    agent = Agent("llm-baseline", (
        "You review a web app's code for real bugs before launch: security, API robustness, data handling, "
        "scaling, concurrency, failure handling. Read the code and report each problem you believe is real with "
        "report_problem, using a short snake_case `check` name (e.g. idor, sql_injection, missing_auth, "
        "no_rate_limit, race_condition, missing_timeout). You cannot run the app. When done, call finish."),
        [], llm, trace)
    agent.tools = file_tools(repo) + [
        Tool("report_problem", "Report one problem.",
             obj({"check": {"type": "string"}, "title": {"type": "string"}, "severity": {"type": "string"},
                  "location": {"type": "string"}}, ["check", "title", "severity", "location"]),
             lambda inp: (findings.append(inp), "Recorded.")[1]),
        Tool("finish", "Done.", obj({"summary": {"type": "string"}}, ["summary"]),
             lambda inp: (agent.finish(inp["summary"]), "Done.")[1]),
    ]
    status = agent.run("Review this repository.").status
    return {"findings": findings, "status": status, "cost_usd": round(budget.spent_usd, 4)}


def targets(args) -> list[tuple[str, Path]]:
    if args.apps:
        return [(name, ROOT / spec["path"]) for name, spec in BENCH_APPS.items()]
    out = []
    tmp = Path(tempfile.mkdtemp(prefix="proofpr-baseline-"))
    for row in csv.DictReader(args.repos.open(encoding="utf-8")):
        dst = tmp / row["full_name"].replace("/", "__")
        subprocess.run(["git", "clone", "-q", "--depth", "1", row["url"], str(dst)], check=False)
        if dst.exists():
            out.append((row["full_name"], dst))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["static", "llm"])
    ap.add_argument("--repos", type=Path, default=Path(__file__).parent / "repos.csv")
    ap.add_argument("--apps", action="store_true", help="Run on the seeded benchmark apps instead of study repos.")
    ap.add_argument("--max-cost", type=float, default=2.0, help="Per-repo cap for the LLM baseline (USD).")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    client = docker.from_env() if args.kind == "static" else None
    for name, path in targets(args):
        work = Path(tempfile.mkdtemp(prefix="proofpr-bl-")) / "src"
        shutil.copytree(path, work, ignore=shutil.ignore_patterns("node_modules", ".git"))
        result = static_scan(work, client) if args.kind == "static" else llm_review(work, args.max_cost)
        out = OUT / f"{args.kind}-{name.replace('/', '__')}.json"
        out.write_text(json.dumps({"target": name, **result}, indent=2), encoding="utf-8")
        count = len(result.get("findings", [])) if args.kind == "llm" else len(result["semgrep"]) + len(result["gitleaks"])
        print(f"{name}: {count} findings -> {out}", flush=True)


if __name__ == "__main__":
    main()
