"""Static repo analysis without the model: framework, port, env vars, routes, data stores.

It gives the Mapper a head start and keeps the scan bootable if the Mapper fails.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "dist", "build", ".next", "__pycache__", ".venv", "coverage", ".turbo", ".vercel"}
CODE_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".py"}
MAX_FILE = 1_000_000

FRAMEWORKS = [  # (dependency, name) - first match wins
    ("next", "nextjs"),
    ("@remix-run/node", "remix"),
    ("@sveltejs/kit", "sveltekit"),
    ("nuxt", "nuxt"),
    ("@nestjs/core", "nestjs"),
    ("fastify", "fastify"),
    ("koa", "koa"),
    ("hono", "hono"),
    ("express", "express"),
    ("vite", "vite"),
]

DATA_STORES = {
    "pg": "postgres", "postgres": "postgres", "@prisma/client": "prisma", "prisma": "prisma",
    "drizzle-orm": "drizzle", "sequelize": "sequelize", "typeorm": "typeorm",
    "mongoose": "mongodb", "mongodb": "mongodb", "sqlite3": "sqlite", "better-sqlite3": "sqlite",
    "@supabase/supabase-js": "supabase", "firebase": "firebase", "firebase-admin": "firebase",
    "redis": "redis", "ioredis": "redis", "mysql2": "mysql", "mysql": "mysql",
}

ROUTE_RE = re.compile(r"""\b(?:app|router|server|api|route)\.(get|post|put|patch|delete|all)\(\s*['"`]([^'"`]+)['"`]""", re.I)
ENV_RES = [
    re.compile(r"process\.env\.([A-Z][A-Z0-9_]*)"),
    re.compile(r"""process\.env\[\s*['"]([A-Z][A-Z0-9_]*)['"]\s*\]"""),
    re.compile(r"import\.meta\.env\.([A-Z][A-Z0-9_]*)"),
    re.compile(r"""os\.environ(?:\.get)?\(?\[?\s*['"]([A-Z][A-Z0-9_]*)['"]"""),
    re.compile(r"""os\.getenv\(\s*['"]([A-Z][A-Z0-9_]*)['"]"""),
]
PORT_RES = [
    re.compile(r"PORT\s*(?:\|\||\?\?)\s*['\"]?(\d{2,5})"),
    re.compile(r"\.listen\(\s*(\d{2,5})"),
    re.compile(r"port\s*[:=]\s*(\d{2,5})"),
]
BUILTIN_ENV = {"NODE_ENV", "PORT", "HOST", "HOSTNAME", "MODE", "DEV", "PROD", "SSR", "BASE_URL", "CI", "VERCEL", "VERCEL_URL"}


@dataclass
class RepoFacts:
    root: Path
    package: dict = field(default_factory=dict)
    deps: dict[str, str] = field(default_factory=dict)
    dev_deps: dict[str, str] = field(default_factory=dict)
    scripts: dict[str, str] = field(default_factory=dict)
    framework: str = "unknown"
    language: str = "unknown"
    port: int | None = None
    env_vars: list[str] = field(default_factory=list)
    routes: list[dict] = field(default_factory=list)
    data_stores: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    tracked_files: list[str] = field(default_factory=list)
    repo_env: set[str] = field(default_factory=set)
    has_dockerfile: bool = False

    def all_deps(self) -> dict[str, str]:
        return {**self.dev_deps, **self.deps}

    def has_dep(self, *names: str) -> bool:
        deps = self.all_deps()
        return any(n in deps or any(d.startswith(n) for d in deps if n.endswith("/")) for n in names)

    def read(self, rel: str) -> str:
        p = self.root / rel
        try:
            if p.stat().st_size > MAX_FILE:
                return ""
            return p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def code_files(self) -> list[str]:
        return [f for f in self.files if Path(f).suffix in CODE_EXT]

    def grep(self, pattern: str | re.Pattern, files: list[str] | None = None, limit: int = 200) -> list[tuple[str, int, str]]:
        regex = re.compile(pattern) if isinstance(pattern, str) else pattern
        hits = []
        for rel in files if files is not None else self.code_files():
            for n, line in enumerate(self.read(rel).split("\n"), 1):
                if regex.search(line):
                    hits.append((rel, n, line.strip()[:240]))
                    if len(hits) >= limit:
                        return hits
        return hits


def analyze(root: Path) -> RepoFacts:
    facts = RepoFacts(root=root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            facts.files.append((Path(dirpath) / name).relative_to(root).as_posix())
    facts.files.sort()
    facts.has_dockerfile = (root / "Dockerfile").exists()
    try:
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, encoding="utf-8")
        facts.tracked_files = out.stdout.split("\n") if out.returncode == 0 else []
    except OSError:
        pass

    if (root / "package.json").exists():
        facts.language = "javascript"
        try:
            facts.package = json.loads(facts.read("package.json") or "{}")
        except json.JSONDecodeError:
            facts.package = {}
        facts.deps = facts.package.get("dependencies") or {}
        facts.dev_deps = facts.package.get("devDependencies") or {}
        facts.scripts = facts.package.get("scripts") or {}
        if any(f.endswith((".ts", ".tsx")) for f in facts.files):
            facts.language = "typescript"
        all_deps = facts.all_deps()
        for dep, name in FRAMEWORKS:
            if dep in all_deps:
                facts.framework = name
                break
    elif any(f in facts.files for f in ("requirements.txt", "pyproject.toml")):
        facts.language = "python"
        reqs = (facts.read("requirements.txt") + facts.read("pyproject.toml")).lower()
        for lib in ("fastapi", "flask", "django"):
            if lib in reqs:
                facts.framework = lib
                break

    env: set[str] = set()
    for rel in facts.code_files():
        text = facts.read(rel)
        for regex in ENV_RES:
            env.update(regex.findall(text))
        for m in ROUTE_RE.finditer(text):
            facts.routes.append({"method": m.group(1).upper(), "path": m.group(2), "file": rel})
        facts.routes += _file_routes(rel, text)
    for example in (".env.example", ".env.sample", ".env.template", ".env.local.example"):
        for line in facts.read(example).split("\n"):
            key = line.split("=", 1)[0].strip()
            if re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                env.add(key)
    # Values the repo itself ships (a committed .env) are the app's real config: never override them.
    for env_file in (".env", ".env.local", ".env.production", ".env.development"):
        if env_file in facts.files:
            for line in facts.read(env_file).split("\n"):
                key = line.split("=", 1)[0].strip()
                if re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                    facts.repo_env.add(key)
    facts.env_vars = sorted(env - BUILTIN_ENV - facts.repo_env)
    facts.data_stores = sorted({v for k, v in DATA_STORES.items() if k in facts.all_deps()})
    facts.port = _detect_port(facts)
    return facts


NEXT_APP_ROUTE = re.compile(r"^(?:src/)?app/(.*?)/?route\.(?:js|ts|mjs)$")
NEXT_PAGES_API = re.compile(r"^(?:src/)?pages/(api/.*?)\.(?:js|ts|jsx|tsx)$")
EXPORTED_METHOD = re.compile(r"export\s+(?:async\s+)?(?:function|const)\s+(GET|POST|PUT|PATCH|DELETE)\b")


def _file_routes(rel: str, text: str) -> list[dict]:
    """Routes defined by file paths: Next.js app router route handlers and pages/api."""
    m = NEXT_APP_ROUTE.match(rel)
    if m:
        path = "/" + "/".join(
            ":" + seg[1:-1].lstrip(".") if seg.startswith("[") else seg
            for seg in m.group(1).split("/") if seg and not (seg.startswith("(") and seg.endswith(")"))
        )
        methods = EXPORTED_METHOD.findall(text) or ["GET"]
        return [{"method": meth, "path": path, "file": rel} for meth in methods]
    m = NEXT_PAGES_API.match(rel)
    if m:
        path = "/" + re.sub(r"\[(\.\.\.)?(\w+)\]", r":\2", m.group(1)).removesuffix("/index")
        return [{"method": "ANY", "path": path, "file": rel}]
    return []


def _detect_port(facts: RepoFacts) -> int | None:
    dockerfile = facts.read("Dockerfile")
    m = re.search(r"^\s*EXPOSE\s+(\d+)", dockerfile, re.M)
    if m:
        return int(m.group(1))
    if facts.framework in ("nextjs", "remix", "nuxt"):
        return 3000
    candidates = [f for f in facts.code_files() if not f.startswith(("public/", "src/components"))]
    for regex in PORT_RES:
        for rel in candidates:
            m = regex.search(facts.read(rel))
            if m and 80 <= int(m.group(1)) <= 65535:
                return int(m.group(1))
    if facts.framework == "vite":
        return 4173
    if facts.framework in ("flask",):
        return 5000
    if facts.framework in ("fastapi", "django"):
        return 8000
    return 3000 if facts.language in ("javascript", "typescript") else None


def fake_env_value(name: str) -> str:
    """A harmless local value for an env var, shaped so the app accepts it."""
    n = name.upper()
    if "DATABASE_URL" in n or n.endswith("POSTGRES_URL") or n == "PG_URL":
        return "postgres://proofpr:proofpr@proofpr-postgres:5432/app"
    if "MONGO" in n:
        return "mongodb://proofpr-mongo:27017/app"
    if "REDIS" in n:
        return "redis://proofpr-redis:6379"
    if n.endswith("_URL") or n.endswith("_URI") or n.endswith("_ENDPOINT"):
        return "http://proofpr-stub:8080"
    if n.endswith("_PORT"):
        return "8080"
    if "EMAIL" in n:
        return "test@example.com"
    if any(w in n for w in ("SECRET", "KEY", "TOKEN", "PASSWORD", "SALT")):
        return "proofpr-fake-" + n.lower().replace("_", "-") + "-0123456789abcdef"
    if n.startswith(("ENABLE_", "USE_")) or n.endswith(("_ENABLED", "_DEBUG")):
        return "false"
    return "proofpr-test"


def static_map(facts: RepoFacts) -> dict:
    """A best-effort app map from static analysis."""
    return {
        "framework": facts.framework,
        "language": facts.language,
        "start": {"has_dockerfile": facts.has_dockerfile, "scripts": facts.scripts},
        "internal_port": facts.port,
        "health_path": next((r["path"] for r in facts.routes if r["method"] == "GET" and re.search(r"health|status|ping", r["path"])), "/"),
        "env_vars": {name: fake_env_value(name) for name in facts.env_vars},
        "api_routes": [{"method": r["method"], "path": r["path"], "file": r["file"]} for r in facts.routes[:200]],
        "data_store": facts.data_stores,
        "source": "static analysis",
    }
