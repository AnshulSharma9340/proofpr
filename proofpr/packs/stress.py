"""Phase 2 packs: Scale, Jobs and scheduling, Database (incl. Supabase and Firebase rules)."""

from __future__ import annotations

import re

from .base import Advisory, Check, Hint, Pack, Probe

STRESS_TOOLS = ("load_test", "scale_app", "set_dependency", "restart_app")

SCALE_CHECKS = [
    Check("stateful_server", "scale", "Breaks when there is more than one server",
          "Use `# proofpr: replicas=2`. Prove that something the user did is lost or refused when the next request "
          "lands on the other server: a login session kept in memory, an uploaded file saved to local disk, a cart "
          "in a server-side variable. Make several follow-up requests so round robin hits both replicas.",
          "high"),
    Check("breaks_under_load", "scale", "Fails under modest traffic",
          "Explore with `load_test`. Prove that at modest concurrency (25 users or fewer) a normal endpoint returns "
          "5xx errors, times out, or the server dies. Do not count slowness alone unless p95 exceeds 5 seconds.",
          "medium"),
    Check("missing_timeout", "scale", "A slow third party hangs the app",
          "Use `# proofpr: dependency_delay_ms=15000`. Prove that one of the app's own endpoints that calls a third "
          "party (payments, email, AI, any URL from an env var) waits more than 10 seconds instead of failing fast.",
          "high"),
    Check("dependency_failure", "scale", "A failing third party crashes the app or corrupts data",
          "Use `# proofpr: dependency_status=503`. Prove the app crashes, returns 500 with a stack trace, or records "
          "success (e.g. marks an order paid) when the third party failed.",
          "high"),
]

JOBS_CHECKS = [
    Check("race_condition", "jobs", "Simultaneous requests break a rule",
          "Fire 20 identical requests at the same moment at endpoints that use up something limited (stock, coupon "
          "uses, seats, wallet balance, one-per-user rewards). Prove the limit is exceeded (e.g. stock goes negative, "
          "a single-use coupon is used twice).",
          "high"),
]

DB_CHECKS = [
    Check("database_outage", "database", "A database outage crashes the app",
          "Use `# proofpr: database_down=true`. Call endpoints that read or write data and prove the server crashes "
          "(connection refused afterwards), hangs past 10 seconds, or returns a stack trace, instead of a clean 503 "
          "while staying up. Check `/health` or `/` afterwards to show whether the process survived.",
          "high"),
    Check("unbounded_query", "database", "A request loads far too much data",
          "Create a few hundred records, then prove an endpoint returns or processes all of them for one request, "
          "or gets clearly slower as data grows (time it at 10 vs 300 records).",
          "medium"),
]

SCHEDULER = re.compile(r"setInterval\(|node-cron|cron\.schedule|new CronJob|agenda\.every|bree|node-schedule|setTimeout\([^)]*,\s*\d{5,}\)")
SESSION_MEMORY = re.compile(r"express-session|cookie-session|const\s+sessions\s*=\s*(\{|new Map)|new\s+Map\(\)\s*;?\s*//.*session", re.I)
DISK_UPLOAD = re.compile(r"multer\(\{?\s*dest|diskStorage|fs\.(writeFile|createWriteStream)\(")
ORM_IN_LOOP = re.compile(r"for\s*\(.*\)\s*\{?[^}]*await\s+(prisma|db|knex|supabase|\w+Model|\w+\.find)", re.S)


class ScalePack(Pack):
    def __init__(self) -> None:
        super().__init__("scale", "Scale", SCALE_CHECKS, tester_tools=STRESS_TOOLS)

    def hints(self, facts, probe: Probe) -> list[Hint]:
        hints = []
        for rel, n, line in facts.grep(SESSION_MEMORY, limit=10):
            uses_store = facts.has_dep("connect-redis", "connect-pg-simple", "connect-mongo", "memorystore") is False
            hints.append(Hint("stateful_server", f"{rel}:{n}", f"session state may live in process memory: {line}" if uses_store else line))
        for rel, n, line in facts.grep(DISK_UPLOAD, limit=10):
            hints.append(Hint("stateful_server", f"{rel}:{n}", f"files written to the server's local disk: {line}"))
        for rel, n, line in facts.grep(r"\b(fetch|axios)\s*\(", limit=40):
            text = facts.read(rel)
            client_side = rel.startswith(("public/", "src/components", "app/components", "components/")) \
                or re.match(r"""\s*['"]use client['"]""", text) is not None
            if not client_side:
                if not re.search(r"timeout|AbortSignal|signal\s*:", text):
                    hints.append(Hint("missing_timeout", f"{rel}:{n}", f"outgoing call without a timeout: {line}"))
                ignored = re.match(r"\s*await\s+(fetch|axios\.\w+)\(", line)  # result not even assigned
                assigned = re.match(r"\s*(?:const|let|var)\s+(\w+)\s*=\s*await\s+fetch\(", line)
                unchecked = assigned and not re.search(rf"\b{assigned.group(1)}\.(ok|status)\b", text)
                if ignored or unchecked:
                    hints.append(Hint("dependency_failure", f"{rel}:{n}",
                                      f"third-party response is never checked (a 4xx/5xx counts as success): {line}"))
        return hints[:30]


class JobsPack(Pack):
    def __init__(self) -> None:
        super().__init__("jobs", "Jobs and scheduling", JOBS_CHECKS)

    def hints(self, facts, probe: Probe) -> list[Hint]:
        hints = []
        for r in facts.routes:
            if r["method"] in ("POST", "PUT", "PATCH") and re.search(r"order|checkout|redeem|coupon|claim|book|reserve|withdraw|transfer|vote|like|apply", r["path"], re.I):
                hints.append(Hint("race_condition", f"{r['method']} {r['path']} ({r['file']})", "uses up something limited: try 20 simultaneous requests"))
        return hints[:20]

    def advisories(self, facts) -> list[Advisory]:
        hits = [h for h in facts.grep(SCHEDULER, limit=10) if not h[0].startswith(("public/", "src/components", "components/"))]
        if not hits or facts.framework == "vite":
            return []
        lines = "; ".join(f"{rel}:{n}" for rel, n, _ in hits[:5])
        return [Advisory(
            "in_process_scheduler", "jobs", "Scheduled jobs run inside the web server", "medium", lines,
            "If the app runs on two servers the job runs twice (double emails, double charges); on serverless hosts or "
            "after a restart it silently stops running.",
            f"timers or cron schedules in server code: {lines}",
            "Move scheduled work to a real scheduler (a cron service, a queue with a single worker, or a hosted cron) "
            "and make each run idempotent.",
        )]


class DatabasePack(Pack):
    def __init__(self) -> None:
        super().__init__("database", "Database", DB_CHECKS)

    def hints(self, facts, probe: Probe) -> list[Hint]:
        hints = []
        express4 = str(facts.deps.get("express", "")).lstrip("^~").startswith("4")
        for rel in facts.code_files():
            text = facts.read(rel)
            async_handlers = len(re.findall(r"async\s*\(\s*req\s*,\s*res", text))
            catches = len(re.findall(r"\bcatch\s*\(|\.catch\(", text))
            if facts.data_stores and express4 and async_handlers > catches and "express-async-errors" not in text:
                hints.append(Hint("database_outage", rel,
                                  "async Express 4 handlers with no try/catch: one failed query is an unhandled rejection that kills the process"))
            m = ORM_IN_LOOP.search(text)
            if m:
                line = text[: m.start()].count("\n") + 1
                hints.append(Hint("unbounded_query", f"{rel}:{line}", "database call inside a loop (N+1 queries)"))
        return hints[:15]

    def advisories(self, facts) -> list[Advisory]:
        out: list[Advisory] = []
        out += _supabase_rls(facts)
        out += _firebase_rules(facts)
        out += _prisma_fk_indexes(facts)
        sql_store = set(facts.data_stores) & {"postgres", "prisma", "drizzle", "sequelize", "typeorm", "mysql"}
        has_migrations = any(re.search(r"(^|/)(migrations|migrate|drizzle)/", f) for f in facts.files)
        if sql_store and not has_migrations:
            out.append(Advisory(
                "no_migrations", "database", "Database changes are not tracked as migrations", "low", "repository",
                "Schema changes made by hand can't be repeated on a new database or rolled back, so deployments drift.",
                f"uses {', '.join(sorted(sql_store))} but has no migrations folder",
                "Use your ORM's migrations (e.g. `prisma migrate dev`) and commit them.",
            ))
        return out


def _supabase_rls(facts) -> list[Advisory]:
    sql_files = [f for f in facts.files if f.endswith(".sql") and ("supabase" in f or "migration" in f)]
    if not sql_files:
        return []
    created, secured = {}, set()
    for rel in sql_files:
        text = facts.read(rel)
        for m in re.finditer(r"create\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?\"?(\w+)\"?", text, re.I):
            created.setdefault(m.group(1).lower(), rel)
        for m in re.finditer(r"alter\s+table\s+(?:public\.)?\"?(\w+)\"?\s+enable\s+row\s+level\s+security", text, re.I):
            secured.add(m.group(1).lower())
    open_tables = {t: rel for t, rel in created.items() if t not in secured}
    if not open_tables or not facts.has_dep("@supabase/supabase-js", "@supabase/ssr", "@supabase/auth-helpers-nextjs"):
        return []
    return [Advisory(
        "supabase_rls_disabled", "database", "Supabase tables without Row Level Security", "critical",
        ", ".join(sorted(set(open_tables.values())))[:200],
        "With Supabase, the browser talks to the database directly. Without Row Level Security, anyone with your "
        "public anon key (it ships in your website) can read or change every row in these tables.",
        f"tables created without `enable row level security`: {', '.join(sorted(open_tables))[:300]}",
        "Run `alter table <name> enable row level security;` for each table and add policies that limit rows to their owner.",
    )]


def _firebase_rules(facts) -> list[Advisory]:
    out = []
    for rel in facts.files:
        if not re.search(r"(firestore|storage|database)\.rules(\.json)?$|database\.rules\.json$", rel):
            continue
        text = facts.read(rel)
        open_rule = re.search(r"allow\s+(read|write|read\s*,\s*write)\s*:\s*if\s+true|\"\.(read|write)\"\s*:\s*true", text)
        expiring = re.search(r"request\.time\s*<\s*timestamp\.date", text)
        if open_rule or expiring:
            out.append(Advisory(
                "firebase_open_rules", "database", f"Firebase rules in {rel} let anyone read or write", "critical", rel,
                "Your Firebase data is reachable from the internet with your public config. These rules let anyone "
                "read or overwrite it (test-mode rules that were never replaced).",
                (open_rule.group(0) if open_rule else expiring.group(0))[:200],
                "Replace them with rules that check `request.auth` and the document's owner before allowing access.",
            ))
    return out


def _prisma_fk_indexes(facts) -> list[Advisory]:
    schema = facts.read("prisma/schema.prisma")
    if not schema or "postgresql" not in schema:
        return []
    missing = []
    for model in re.finditer(r"model\s+(\w+)\s*\{(.*?)\n\}", schema, re.S):
        name, body = model.group(1), model.group(2)
        indexed = set(re.findall(r"@@(?:index|unique|id)\(\[([^\]]+)\]", body))
        indexed_fields = {f.strip() for group in indexed for f in group.split(",")}
        indexed_fields |= set(re.findall(r"^\s*(\w+)\s+\S+.*@(?:unique|id)\b", body, re.M))
        for fields in re.findall(r"@relation\([^)]*fields:\s*\[([^\]]+)\]", body):
            first = fields.split(",")[0].strip()
            if first not in indexed_fields:
                missing.append(f"{name}.{first}")
    if not missing:
        return []
    return [Advisory(
        "missing_fk_index", "database", "Foreign keys without an index", "medium", "prisma/schema.prisma",
        "Postgres does not index foreign keys automatically, so pages that list a user's records get slower as the table grows.",
        f"relation fields with no index: {', '.join(missing[:10])}",
        "Add `@@index([field])` for each of these fields and run a migration.",
    )]


def stress_packs() -> list[Pack]:
    return [ScalePack(), JobsPack(), DatabasePack()]
