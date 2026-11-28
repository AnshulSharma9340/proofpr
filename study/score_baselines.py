"""Score the baselines against the benchmark's planted bugs.

    python -m study.score_baselines

Static tools report rule ids and the LLM-only reviewer reports free-form check names, so both
are mapped to our check ids with keyword rules. A planted bug counts as flagged when a
baseline finding maps to its check (or an alias). Everything else is an unconfirmed claim:
the baselines cannot run the app, so nothing they report is proven.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPS = json.loads((ROOT / "bench" / "apps.json").read_text(encoding="utf-8"))
OUT = Path(__file__).resolve().parent / "baselines"

KEYWORDS = [  # (regex on a finding's check/rule/title, our check id)
    (r"idor|access.control|authori[sz]ation|ownership|other.users?|insecure.direct", "idor"),
    (r"sql.?inj|injection", "sql_injection"),
    (r"missing.auth|unauth|no.auth|authentication.missing|admin.*(open|public)|unprotected", "missing_auth"),
    (r"rate.?limit|brute", "no_rate_limit"),
    (r"cors", "open_cors"),
    (r"secret|api.?key|credential|jwt|service.?role|hard.?coded|leak", "leaked_secret"),
    (r"race|toctou|concurren|overs[eo]ll", "race_condition"),
    (r"double|idempot|duplicate", "double_submit"),
    (r"crash|unhandled|uncaught|bad.input|null|undefined|500", "crash_on_bad_input"),
    (r"validat|negative|quantity", "missing_validation"),
    (r"webhook|signature", "unverified_webhook"),
    (r"pagina|unbounded|limit", "no_pagination"),
    (r"stateful|memory.?store|in.memory|sticky|horizontal|multiple (servers|instances)|session.*(lost|replica|instance)", "stateful_server"),
    (r"timeout|hang", "missing_timeout"),
    (r"(payment|provider|third.party|upstream).*(fail|error|status)|response.*(not|never).*check|res\.ok", "dependency_failure"),
    (r"database.*(down|outage|unavailable|connection)|db.*(error|fail)", "database_outage"),
    (r"plain.?text.*pass|password.*(plain|hash)", "plaintext_passwords"),
]


def to_checks(text: str) -> set[str]:
    t = text.lower().replace("_", " ")
    return {check for pattern, check in KEYWORDS if re.search(pattern, t)}


def score(kind: str) -> dict:
    rows, flagged, planted, claims = [], 0, 0, 0
    for name, spec in APPS.items():
        path = OUT / f"{kind}-{name}.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if kind == "llm":
            items = [f"{f.get('check', '')} {f.get('title', '')}" for f in data.get("findings", [])]
        else:
            items = [x.get("rule", "") for x in data.get("semgrep", []) + data.get("gitleaks", [])]
        mapped = [to_checks(i) for i in items]
        hit = 0
        for bug in spec["bugs"]:
            names = {bug["check"], *bug.get("alias", [])}
            if any(names & m for m in mapped):
                hit += 1
        planted += len(spec["bugs"])
        flagged += hit
        claims += len(items)
        rows.append({"app": name, "planted": len(spec["bugs"]), "flagged": hit, "reported": len(items),
                     "cost_usd": data.get("cost_usd")})
    return {"kind": kind, "planted": planted, "flagged": flagged, "reported": claims, "rows": rows}


def main() -> None:
    lines = ["# Baselines vs the seeded benchmark", ""]
    for kind, label in (("static", "Semgrep + Gitleaks"), ("llm", "LLM reviewer, no runtime (same model as ProofPR)")):
        s = score(kind)
        if not s["rows"]:
            continue
        lines += [f"## {label}: {s['flagged']}/{s['planted']} planted bugs flagged, {s['reported']} findings reported (none proven)",
                  "", "| App | Planted bugs flagged | Findings reported |", "| --- | --- | --- |"]
        lines += [f"| {r['app']} | {r['flagged']}/{r['planted']} | {r['reported']} |" for r in s["rows"]]
        lines.append("")
    text = "\n".join(lines)
    (OUT / "SUMMARY.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
