"""API pack."""

from __future__ import annotations

import re

from .base import Check, Hint, Pack, Probe

CHECKS = [
    Check("crash_on_bad_input", "api", "Bad input crashes the server or returns 500",
          "Send malformed JSON, missing fields, wrong types, huge strings and negative numbers to endpoints that "
          "accept input. Prove that the server answers 5xx, hangs, or dies (connection refused afterwards), "
          "instead of a 4xx with a clear message.",
          "high"),
    Check("double_submit", "api", "Same request twice creates duplicates",
          "Send the same create/order/payment request twice at the same moment (a double click). Prove that two "
          "records are created where the user meant one. The fix is usually an idempotency key or a short-window "
          "duplicate check on the server.",
          "high"),
    Check("missing_validation", "api", "Invalid data is accepted and stored",
          "Prove that clearly invalid data (negative quantity or price, quantity 0 or 1e9, empty required fields, "
          "wrong formats) is accepted and changes stored state or money totals.",
          "medium"),
    Check("no_pagination", "api", "List endpoints return everything at once",
          "Create many records (e.g. 300) and prove a list endpoint returns all of them in one response with no "
          "limit or page parameter honoured.",
          "medium"),
    Check("unverified_webhook", "api", "Webhook accepts forged events",
          "For payment or third-party webhook endpoints, send a forged event (e.g. 'payment succeeded') without a valid "
          "signature and prove the app accepts it and changes state.",
          "critical"),
    Check("error_leak", "api", "Errors leak stack traces or internals",
          "Prove that an error response contains a stack trace, file paths, SQL, or internal config.",
          "low"),
]

NUMERIC_INPUT = re.compile(r"(Number|parseInt|parseFloat)\(\s*[\w.]*(quantity|qty|amount|price|count|total|units|seats)\w*", re.I)
RANGE_CHECK = re.compile(r"(quantity|qty|amount|price|count|total|units|seats)\w*\s*(<=?|>=?)\s*0|Number\.isInteger|\.min\(|\.positive\(|\.int\(", re.I)
TIMEOUT_HINT = re.compile(r"\b(fetch|axios\.(get|post|put|patch|delete)|axios)\(")
TIMEOUT_OK = re.compile(r"timeout|AbortSignal|AbortController|signal\s*:")
WEBHOOK_VERIFY = re.compile(r"constructEvent|timingSafeEqual|verifySignature|svix|webhook-signature|x-hub-signature|createHmac")


class ApiPack(Pack):
    def __init__(self) -> None:
        super().__init__("api", "API", CHECKS)

    def hints(self, facts, probe: Probe) -> list[Hint]:
        hints: list[Hint] = []
        for r in facts.routes:
            if r["method"] in ("POST", "PUT", "PATCH"):
                if re.search(r"order|checkout|pay|purchase|booking|book|transfer|subscribe|invoice|donat", r["path"], re.I):
                    hints.append(Hint("double_submit", f"{r['method']} {r['path']} ({r['file']})", "creates something that costs money or stock"))
                hints.append(Hint("crash_on_bad_input", f"{r['method']} {r['path']} ({r['file']})", "accepts a request body"))
            if "webhook" in r["path"].lower():
                text = facts.read(r["file"])
                if not WEBHOOK_VERIFY.search(text):
                    hints.append(Hint("unverified_webhook", f"{r['method']} {r['path']} ({r['file']})", "no signature verification found in this file"))
        for rel, n, line in facts.grep(r"\.(findMany|find|findAll)\(\s*\)|\.from\(['\"]\w+['\"]\)\.select\(|SELECT\s+\*?[\w\s,.*]*\s+FROM\s", limit=40):
            if not re.search(r"LIMIT|\.limit\(|take:|\.range\(|per_page|pageSize|COUNT\(", line, re.I):
                hints.append(Hint("no_pagination", f"{rel}:{n}", f"query with no limit: {line}"))
        for rel, n, line in facts.grep(NUMERIC_INPUT, limit=20):
            if not RANGE_CHECK.search(facts.read(rel)):
                hints.append(Hint("missing_validation", f"{rel}:{n}", f"numeric input with no range check: {line}"))
        for rel, n, line in facts.grep(r"(req\.body|req\.query|req\.params)\.[a-zA-Z_]+\.(trim|toLowerCase|toUpperCase|slice|split|length|map)", limit=30):
            hints.append(Hint("crash_on_bad_input", f"{rel}:{n}", f"uses an input field without checking it exists: {line}"))
        for rel in facts.code_files():
            text = facts.read(rel)
            if TIMEOUT_HINT.search(text) and not TIMEOUT_OK.search(text) and not rel.startswith(("public/", "src/components", "app/components")):
                hints.append(Hint("crash_on_bad_input", rel, "outgoing HTTP calls with no timeout (a slow third party can hang requests)"))
        return _dedupe(hints)[:60]


def _dedupe(hints: list[Hint]) -> list[Hint]:
    seen, out = set(), []
    for h in hints:
        key = (h.check, h.where)
        if key not in seen:
            seen.add(key)
            out.append(h)
    return out
