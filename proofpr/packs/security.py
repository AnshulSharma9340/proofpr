"""Security pack."""

from __future__ import annotations

import re

from .base import Advisory, Check, Hint, Pack, Probe
from .npm import inspect_packages

# Known secret formats, plus a generic "secret-looking name = long literal" rule.
SECRET_PATTERNS = [
    ("Stripe secret key", re.compile(r"\b(sk|rk)_(live|test)_[0-9a-zA-Z]{16,}")),
    ("OpenAI API key", re.compile(r"\bsk-(proj-)?[A-Za-z0-9_\-]{20,}")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}")),
    ("AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("GitHub token", re.compile(r"\b(ghp|gho|ghu|ghs|github_pat)_[0-9A-Za-z_]{20,}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[0-9A-Za-z\-]{10,}")),
    ("Private key", re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Supabase service_role JWT", re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]*c2VydmljZV9yb2xl[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]+")),
]
GENERIC_SECRET = re.compile(
    r"""(?i)\b([A-Z0-9_]*(?:secret|api[_-]?key|private[_-]?key|access[_-]?token|admin[_-]?key|auth[_-]?token|password)[A-Z0-9_]*)\s*[:=]\s*['"`]([^'"`\s]{12,})['"`]"""
)
PUBLIC_OK = re.compile(r"(?i)publishable|pk_(live|test)|anon|public|recaptcha_site|NEXT_PUBLIC_SUPABASE_ANON")

SQL_BUILT = re.compile(
    r"""(query|execute|raw|\$queryRawUnsafe|\$executeRawUnsafe|exec)\s*\(\s*`[^`]*(SELECT|INSERT|UPDATE|DELETE|WHERE)[^`]*\$\{"""
    r"""|(query|execute|exec)\s*\(\s*['"][^'"]*(SELECT|INSERT|UPDATE|DELETE|WHERE)[^'"]*['"]\s*\+""",
    re.I,
)
LIMITER_DEPS = ("express-rate-limit", "rate-limiter-flexible", "@upstash/ratelimit", "express-slow-down",
                "@fastify/rate-limit", "koa-ratelimit", "hono-rate-limiter", "limiter", "bottleneck", "@nestjs/throttler")
HASH_DEPS = ("bcrypt", "bcryptjs", "argon2", "@node-rs/argon2", "@node-rs/bcrypt", "scrypt-js")

CHECKS = [
    Check("leaked_secret", "security", "Secret shipped to the browser",
          "A secret or privileged key is sent to the browser. Look at the JavaScript the browser downloads (and any "
          "`NEXT_PUBLIC_`/`VITE_` variables holding secrets). Prove it by fetching the served JS, extracting the key, "
          "and showing it grants access it should not (e.g. an admin endpoint). Publishable keys meant for browsers are fine.",
          "critical"),
    Check("idor", "security", "One user can access another user's data",
          "Log in as two different users (seeded accounts or new signups). Show user A can read, change or delete user "
          "B's records through an API that should check ownership.",
          "critical"),
    Check("missing_auth", "security", "Private endpoint works without logging in",
          "Call endpoints that return or change private data with no session at all. Prove that private data comes "
          "back or a change is made without authentication.",
          "critical"),
    Check("no_rate_limit", "security", "No limit on rapid attempts",
          "Login, signup, OTP/password-reset and AI/paid endpoints should limit rapid attempts. Prove that 50 rapid "
          "failed attempts all go through without any HTTP 429 or lockout.",
          "high"),
    Check("open_cors", "security", "Any website can call the API with the user's session",
          "Send requests with `Origin: https://attacker.example`. It is a problem when the response allows that origin "
          "(reflected or `*`) together with credentials, on endpoints that use cookies or return private data.",
          "high"),
    Check("sql_injection", "security", "User input is pasted into database queries",
          "Find queries built by string concatenation or template literals with request data. Prove it with input "
          "that changes the query's meaning: e.g. a search that returns other users' rows, or a login that succeeds "
          "without the password. Never run destructive payloads (no DROP, DELETE or UPDATE).",
          "critical"),
    Check("plaintext_passwords", "security", "Passwords stored in plain text",
          "Show that a password is stored or returned as-is: e.g. an API (admin, debug, profile) returns the password "
          "field equal to what the user signed up with.",
          "high"),
]


class SecurityPack(Pack):
    def __init__(self) -> None:
        super().__init__("security", "Security", CHECKS)

    def hints(self, facts, probe: Probe) -> list[Hint]:
        hints: list[Hint] = []
        for script in probe.explorer.get("scripts", []):
            for label, where, sample in find_secrets(script.get("content", "")):
                hints.append(Hint("leaked_secret", f"{script['url']} ({where})", f"{label}: {sample}"))
        for rel, n, line in facts.grep(r"NEXT_PUBLIC_[A-Z0-9_]*(SECRET|SERVICE_ROLE|PRIVATE|PASSWORD)|VITE_[A-Z0-9_]*(SECRET|SERVICE_ROLE|PRIVATE|PASSWORD)"):
            hints.append(Hint("leaked_secret", f"{rel}:{n}", f"public env var with a secret-like name: {line}"))
        if facts.language in ("javascript", "typescript") and not facts.has_dep(*LIMITER_DEPS):
            auth_routes = [r for r in facts.routes if re.search(r"login|signin|signup|register|otp|reset|verify|password|auth", r["path"], re.I)]
            if auth_routes:
                hints.append(Hint("no_rate_limit", ", ".join(f"{r['method']} {r['path']}" for r in auth_routes[:6]),
                                  "no rate-limiting library in package.json"))
        if facts.grep(re.compile(r"password", re.I)) and not facts.has_dep(*HASH_DEPS) and not facts.grep(r"pbkdf2|scrypt|createHash\(['\"]sha"):
            hints.append(Hint("plaintext_passwords", "package.json", "code handles passwords but no hashing library or KDF is used"))
        for rel, n, line in facts.grep(SQL_BUILT, limit=20):
            hints.append(Hint("sql_injection", f"{rel}:{n}", f"query built from strings: {line}"))
        for r in facts.routes:
            if re.search(r"/admin|/users\b|/debug|/internal|/export", r["path"], re.I):
                hints.append(Hint("missing_auth", f"{r['method']} {r['path']} ({r['file']})", "sensitive-looking route: confirm it requires the right user"))
            if re.search(r":id|:[a-zA-Z]+Id|\[id\]|\{id\}", r["path"]):
                hints.append(Hint("idor", f"{r['method']} {r['path']} ({r['file']})", "route takes a record id: confirm it checks ownership"))
        if probe.base_url and probe.http:
            hints += cors_probe(probe)
        return hints[:60]

    def advisories(self, facts) -> list[Advisory]:
        out: list[Advisory] = []
        env_files = [f for f in facts.tracked_files if re.search(r"(^|/)\.env(\.[a-z]+)?$", f) and not re.search(r"example|sample|template", f)]
        for rel in env_files:
            keys = [line.split("=", 1)[0].strip() for line in facts.read(rel).split("\n") if "=" in line and not line.startswith("#")]
            if keys:
                out.append(Advisory(
                    "committed_env", "security", f"Secrets file {rel} is committed to git", "high", rel,
                    "Anyone who can see this repository (or its history) can read the keys in this file.",
                    f"{rel} is tracked by git and defines: {', '.join(keys[:12])}",
                    "Remove it from git (git rm --cached), add it to .gitignore, and rotate every key it contained.",
                ))
        out += _secrets_in_history(facts)
        for issue in inspect_packages(facts.deps):
            out.append(Advisory(
                "suspicious_package", "security", issue["title"], issue["severity"], "package.json",
                issue["explanation"], issue["evidence"], issue["recommendation"],
            ))
        return out


JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.(eyJ[A-Za-z0-9_\-]{8,})\.[A-Za-z0-9_\-]{8,}")
PRIVILEGED_ROLES = {"service_role", "admin", "supabase_admin", "postgres"}


def _jwt_role(payload_b64: str) -> str | None:
    import base64
    import json
    try:
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(padded)).get("role")
    except (ValueError, json.JSONDecodeError, AttributeError):
        return None


def _secrets_in_history(facts) -> list[Advisory]:
    """Secrets that were committed at some point, even if the file was later changed or deleted."""
    import subprocess
    try:
        out = subprocess.run(["git", "log", "-p", "-n", "300", "--no-color", "--unified=0"], cwd=facts.root,
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    hits, current_file = [], None
    for line in out[:5_000_000].split("\n"):
        if line.startswith("+++ b/"):
            current_file = line[6:]
        elif line.startswith("-") and not line.startswith("---"):  # removed lines: still in history
            for label, _, sample in find_secrets(line):
                hits.append(f"{current_file}: {label} {sample}")
    if not hits:
        return []
    return [Advisory(
        "secret_in_history", "security", "A secret was removed from the code but is still in git history", "high",
        ", ".join(sorted({h.split(':')[0] for h in hits}))[:200],
        "Deleting a key from the code does not delete it from the repository's history; anyone with access can still read it.",
        "; ".join(hits[:5]),
        "Rotate (replace) the key with its provider. Rewriting history is optional once the old key no longer works.",
    )]


def find_secrets(text: str) -> list[tuple[str, str, str]]:
    found = []
    for m in JWT.finditer(text):
        role = _jwt_role(m.group(1))
        if role in PRIVILEGED_ROLES:
            found.append((f"JWT with privileged role `{role}` (e.g. a Supabase service_role key)", f"offset {m.start()}", _mask(m.group(0))))
    for label, regex in SECRET_PATTERNS:
        for m in regex.finditer(text):
            found.append((label, f"offset {m.start()}", _mask(m.group(0))))
    for m in GENERIC_SECRET.finditer(text):
        name, value = m.group(1), m.group(2)
        if PUBLIC_OK.search(name) or value.startswith(("http", "/", "./")) or " " in value:
            continue
        found.append((f"secret-looking value in `{name}`", f"offset {m.start()}", _mask(value)))
    return found[:20]


def _mask(value: str) -> str:
    return value if len(value) <= 8 else value[:6] + "..." + value[-4:]


def cors_probe(probe: Probe) -> list[Hint]:
    hints = []
    evil = "https://attacker.example"
    for path in ("/", "/api", "/api/me", "/api/user", "/api/users"):
        try:
            r = probe.http("GET", probe.base_url + path, headers={"Origin": evil}, timeout=5)
        except Exception:
            continue
        acao = r.headers.get("access-control-allow-origin")
        acac = r.headers.get("access-control-allow-credentials")
        # `*` without credentials is harmless for cookie sessions; a reflected origin is not.
        if r.status_code < 500 and (acao == evil or (acao == "*" and acac == "true")):
            hints.append(Hint("open_cors", f"GET {path}", f"Access-Control-Allow-Origin: {acao}, Allow-Credentials: {acac}"))
    return hints
