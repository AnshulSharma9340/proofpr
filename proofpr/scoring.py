"""Production Readiness Score: each pack starts at 100 and loses points per proven finding."""

from __future__ import annotations

from .config import CHECK_PACKS, SEVERITY_WEIGHTS
from .context import Finding

PHASE0_PACKS = ("security", "api")


def score(findings: list[Finding], after_fixes: bool) -> dict:
    counted = [f for f in findings if not (after_fixes and f.status == "fixed")]
    packs = list(PHASE0_PACKS)
    if any(CHECK_PACKS.get(f.check, "other") == "other" for f in findings):
        packs.append("other")
    result: dict[str, int] = {}
    for pack in packs:
        lost = sum(
            SEVERITY_WEIGHTS.get(f.severity, 15)
            for f in counted
            if CHECK_PACKS.get(f.check, "other") == pack
        )
        result[pack] = max(0, 100 - lost)
    result["overall"] = round(sum(result[p] for p in packs) / len(packs))
    return result
