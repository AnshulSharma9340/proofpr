"""Production Readiness Score.

Each pack starts at 100 and loses points for every proven finding and every
configuration finding in it, weighted by severity. The overall score is the
mean of the packs that ran. Fixed findings stop counting in the "after" score.
"""

from __future__ import annotations

from .config import SEVERITY_WEIGHTS


def score(findings: list, advisories: list, pack_names: list[str], after_fixes: bool) -> dict:
    result: dict[str, int] = {}
    names = list(pack_names)
    if any(getattr(f, "pack", "other") not in names for f in findings):
        names.append("other")
    for pack in names:
        lost = sum(
            SEVERITY_WEIGHTS.get(f.severity, 15)
            for f in findings
            if getattr(f, "pack", "other") == pack and not (after_fixes and f.status == "fixed")
        )
        lost += sum(SEVERITY_WEIGHTS.get(a.severity, 15) for a in advisories if a.pack == pack)
        result[pack] = max(0, 100 - lost)
    result["overall"] = round(sum(result[p] for p in names) / len(names)) if names else 100
    return result
