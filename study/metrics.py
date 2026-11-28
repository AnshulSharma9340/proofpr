"""Turn study results and manual labels into the numbers for the report.

    python -m study.metrics

Inputs:
  study/results/*.json      one per scanned repo (from run_study)
  study/labels.csv          scan_id,finding_id,reviewer1,reviewer2,final   (real | not_real)
  study/baselines/*.json    optional, from study.baselines
Outputs:
  study/results.md          the tables for the results chapter (aggregate only: no repo names)
  study/category_counts.csv what vibe-coded apps get wrong most often
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

STUDY = Path(__file__).resolve().parent


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    if not a or len(a) != len(b):
        return None
    labels = sorted(set(a) | set(b))
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    expected = sum((a.count(lab) / n) * (b.count(lab) / n) for lab in labels)
    return 1.0 if expected == 1 else round((observed - expected) / (1 - expected), 3)


def load_results() -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((STUDY / "results").glob("*.json"))]


def load_labels() -> list[dict]:
    path = STUDY / "labels.csv"
    return list(csv.DictReader(path.open(encoding="utf-8"))) if path.exists() else []


def compute(results: list[dict], labels: list[dict]) -> dict:
    scanned = [r for r in results if "error" not in r]
    booted = [r for r in scanned if r.get("booted")]
    findings = [(r["scan_id"], f) for r in scanned for f in r.get("findings", [])]
    by_key = {(lab["scan_id"], lab["finding_id"]): lab for lab in labels}
    labelled = [by_key[(s, f["id"])] for s, f in findings if (s, f["id"]) in by_key]
    real = [lab for lab in labelled if lab.get("final") == "real"]
    both = [lab for lab in labelled if lab.get("reviewer1") and lab.get("reviewer2")]
    fixes = [f for _, f in findings if f.get("status") in ("fixed", "unfixed")]
    checks = Counter(f["check"] for _, f in findings)
    advisories = Counter(a["check"] for r in scanned for a in r.get("advisories", []))
    return {
        "repos": len(results),
        "scanned": len(scanned),
        "errors": len(results) - len(scanned),
        "boot_rate": round(len(booted) / len(scanned), 3) if scanned else None,
        "proven_findings": len(findings),
        "repos_with_findings": sum(1 for r in scanned if r.get("findings")),
        "labelled": len(labelled),
        "precision": round(len(real) / len(labelled), 3) if labelled else None,
        "reviewer_agreement_kappa": cohen_kappa([x["reviewer1"] for x in both], [x["reviewer2"] for x in both]),
        "fix_rate": round(sum(f["status"] == "fixed" for f in fixes) / len(fixes), 3) if fixes else None,
        "cost_total_usd": round(sum(r.get("cost_usd", 0) for r in results), 2),
        "cost_per_scan_usd": round(sum(r.get("cost_usd", 0) for r in scanned) / len(scanned), 3) if scanned else None,
        "minutes_per_scan": round(sum(r.get("minutes", 0) for r in scanned) / len(scanned), 2) if scanned else None,
        "proven_by_check": checks.most_common(),
        "advisories_by_check": advisories.most_common(),
        "repos_by_advisory": {k: round(v / len(scanned), 3) for k, v in advisories.items()} if scanned else {},
    }


def render(m: dict) -> str:
    rows = [
        ("Repos in the study", m["repos"]), ("Scanned without errors", m["scanned"]),
        ("Boot rate (started in the sandbox)", m["boot_rate"]), ("Proven findings", m["proven_findings"]),
        ("Repos with at least one proven finding", m["repos_with_findings"]), ("Findings labelled by hand", m["labelled"]),
        ("Precision (labelled real / labelled)", m["precision"]), ("Reviewer agreement (Cohen's kappa)", m["reviewer_agreement_kappa"]),
        ("Fix rate (accepted by the Verifier)", m["fix_rate"]), ("Cost per scan (USD)", m["cost_per_scan_usd"]),
        ("Minutes per scan", m["minutes_per_scan"]), ("Total cost (USD)", m["cost_total_usd"]),
    ]
    out = ["# Study results (aggregate only)", "", "| Metric | Value |", "| --- | --- |"]
    out += [f"| {k} | {'—' if v is None else v} |" for k, v in rows]
    out += ["", "## Proven problems by check", "", "| Check | Count |", "| --- | --- |"]
    out += [f"| {k} | {v} |" for k, v in m["proven_by_check"]]
    out += ["", "## Configuration findings: share of repos", "", "| Finding | Share of repos |", "| --- | --- |"]
    out += [f"| {k} | {v:.0%} |" for k, v in sorted(m["repos_by_advisory"].items(), key=lambda kv: -kv[1])]
    return "\n".join(out) + "\n"


def main() -> None:
    m = compute(load_results(), load_labels())
    (STUDY / "results.md").write_text(render(m), encoding="utf-8")
    with (STUDY / "category_counts.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["kind", "check", "count"])
        for k, v in m["proven_by_check"]:
            w.writerow(["proven", k, v])
        for k, v in m["advisories_by_check"]:
            w.writerow(["advisory", k, v])
    print(render(m))


if __name__ == "__main__":
    main()
