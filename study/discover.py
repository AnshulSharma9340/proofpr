"""Find candidate vibe-coded repositories on GitHub (read-only search through the gh CLI).

    python -m study.discover --per-query 60 --out study/candidates.csv

Markers are phrases that AI app builders leave in READMEs and configs. The output is a
candidate list; study/repos.csv is the frozen, reviewed subset that the study actually runs.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import time
from pathlib import Path

QUERIES = [
    ("lovable", '"Welcome to your Lovable project" in:readme'),
    ("lovable", '"lovable.dev" in:readme'),
    ("bolt", '"bolt.new" in:readme'),
    ("v0", '"v0.dev" in:readme'),
    ("replit", '"replit agent" in:readme'),
    ("cursor", '"built with cursor" in:readme'),
]
FIELDS = ["full_name", "url", "marker", "language", "license", "stars", "updated", "default_branch", "archived"]
RUNNABLE_LICENSES = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "mpl-2.0", "unlicense", "0bsd"}


def search(query: str, limit: int) -> list[dict]:
    out = subprocess.run(
        ["gh", "search", "repos", query, "--limit", str(limit), "--json",
         "fullName,url,language,license,stargazersCount,updatedAt,defaultBranch,isArchived"],
        capture_output=True, text=True, encoding="utf-8",
    )
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip())
    return json.loads(out.stdout or "[]")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-query", type=int, default=60)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "candidates.csv")
    args = ap.parse_args()
    seen: dict[str, dict] = {}
    for marker, query in QUERIES:
        try:
            results = search(query, args.per_query)
        except RuntimeError as e:
            print(f"  {marker}: search failed: {e}")
            continue
        for r in results:
            name = r["fullName"]
            if name in seen or r.get("isArchived"):
                continue
            if (r.get("language") or "") not in ("TypeScript", "JavaScript"):
                continue
            seen[name] = {
                "full_name": name, "url": r["url"], "marker": marker, "language": r.get("language"),
                "license": ((r.get("license") or {}).get("key") or "none"), "stars": r.get("stargazersCount", 0),
                "updated": r.get("updatedAt", ""), "default_branch": r.get("defaultBranch", "main"),
                "archived": r.get("isArchived", False),
            }
        print(f"  {marker}: {len(results)} results, {len(seen)} unique candidates so far", flush=True)
        time.sleep(3)  # stay well under the search API's rate limit
    rows = sorted(seen.values(), key=lambda r: (-int(r["stars"] or 0), r["full_name"]))
    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    runnable = sum(1 for r in rows if r["license"] in RUNNABLE_LICENSES)
    print(f"{len(rows)} candidates written to {args.out} ({runnable} with a permissive licence)")


if __name__ == "__main__":
    main()
