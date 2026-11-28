"""Pack registry."""

from __future__ import annotations

from .api import ApiPack
from .base import Advisory, Check, Hint, Pack, Probe
from .ops import OpsPack
from .security import SecurityPack


def default_packs() -> list[Pack]:
    packs: list[Pack] = [SecurityPack(), ApiPack(), OpsPack()]
    try:  # Phase 2 packs register themselves when present
        from .stress import stress_packs
        packs += stress_packs()
    except ImportError:
        pass
    return packs


def all_checks(packs: list[Pack]) -> list[Check]:
    return [c for p in packs for c in p.checks]


def pack_of(check_id: str, packs: list[Pack]) -> str:
    for p in packs:
        if any(c.id == check_id for c in p.checks):
            return p.name
    return "other"


__all__ = ["Advisory", "Check", "Hint", "Pack", "Probe", "default_packs", "all_checks", "pack_of"]
