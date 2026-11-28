"""Checks dependencies against the public npm registry: packages that don't exist
(often invented by AI and later registered by attackers) and very new, barely used packages."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

CACHE = Path.home() / ".proofpr" / "npm-cache.json"
CACHE_TTL = 24 * 3600


def _load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict) -> None:
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass


def _lookup(name: str, client: httpx.Client) -> dict:
    url = f"https://registry.npmjs.org/{name.replace('/', '%2F')}"
    r = client.get(url, headers={"Accept": "application/vnd.npm.install-v1+json"})  # small document
    if r.status_code == 404:
        return {"exists": False}
    r.raise_for_status()
    downloads = None
    try:
        d = client.get(f"https://api.npmjs.org/downloads/point/last-week/{name}")
        if d.status_code == 200:
            downloads = d.json().get("downloads")
    except httpx.HTTPError:
        pass
    created = None
    if downloads is None or downloads < 500:  # only rarely used packages need the (large) full document
        created = (client.get(url).json().get("time") or {}).get("created")
    return {"exists": True, "created": created, "weekly_downloads": downloads}


def inspect_packages(deps: dict[str, str], enabled: bool = True) -> list[dict]:
    if not enabled or not deps:
        return []
    cache = _load_cache()
    issues = []
    now = time.time()
    try:
        with httpx.Client(timeout=8) as client:
            for name, version in deps.items():
                version = str(version)
                if version.startswith(("file:", "link:", "workspace:", "git", "http", "portal:", "github:")):
                    continue
                if version.startswith("npm:"):  # an alias: check the package it really installs
                    name = alias_target(version)
                entry = cache.get(name)
                if not entry or now - entry.get("_at", 0) > CACHE_TTL:
                    try:
                        entry = {**_lookup(name, client), "_at": now}
                    except httpx.HTTPError:
                        continue
                    cache[name] = entry
                issue = _judge(name, entry)
                if issue:
                    issues.append(issue)
    finally:
        _save_cache(cache)
    return issues


def alias_target(version: str) -> str:
    """`npm:@scope/pkg@^1.2` -> `@scope/pkg`; `npm:pkg@2` -> `pkg`."""
    rest = version[4:]
    cut = rest.find("@", 1 if rest.startswith("@") else 0)
    return rest[:cut] if cut > 0 else rest


def _judge(name: str, entry: dict) -> dict | None:
    if not entry.get("exists") and name.startswith("@"):
        return None  # scoped packages are often private: a public 404 proves nothing
    if not entry.get("exists"):
        return {
            "title": f"Dependency `{name}` does not exist on npm",
            "severity": "critical",
            "explanation": "The app depends on a package that is not published. AI assistants sometimes invent package "
                           "names; attackers register such names with malicious code.",
            "evidence": f"https://registry.npmjs.org/{name} returns 404",
            "recommendation": f"Remove `{name}` or replace it with the real, well-known package you meant.",
        }
    created, downloads = entry.get("created"), entry.get("weekly_downloads")
    if created:
        age_days = (datetime.now(timezone.utc) - datetime.fromisoformat(created.replace("Z", "+00:00"))).days
        if age_days < 30 and (downloads is None or downloads < 500):
            return {
                "title": f"Dependency `{name}` is very new and barely used",
                "severity": "medium",
                "explanation": "Brand-new packages with almost no users are a common way to slip malware into apps.",
                "evidence": f"published {age_days} days ago, {downloads if downloads is not None else 'unknown'} downloads last week",
                "recommendation": f"Check that `{name}` is the package you intended and review its code before using it.",
            }
    return None
