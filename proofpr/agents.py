"""Builds each agent role: its prompt, its tools, and its task."""

from __future__ import annotations

import json
from pathlib import Path

from .context import Finding, ScanContext
from .harness.guardrails import BudgetExceeded
from .harness.llm import LLM
from .harness.loop import Agent, AgentResult
from .harness.tools import Tool, ToolError, obj
from .harness.tools.app import app_tools, shell_tool
from .harness.tools.files import file_tools
from .harness.tools.proof import proof_tools, run_test, test_file
from .packs import pack_of

ROLES = Path(__file__).parent / "harness" / "roles"
SEVERITIES = ["critical", "high", "medium", "low"]


def _prompt(name: str) -> str:
    return (ROLES / f"{name}.md").read_text(encoding="utf-8")


def tester_prompt(ctx: ScanContext) -> str:
    groups = []
    for pack in ctx.packs:
        if not pack.checks:
            continue
        lines = [f"### {pack.title}"]
        for c in pack.checks:
            lines.append(f"- `{c.id}` ({c.title}; usually {c.default_severity}): {c.guidance}")
        groups.append("\n".join(lines))
    directives = ""
    tools = {t for p in ctx.packs for t in p.tester_tools}
    if tools:
        from .stress_tools import DIRECTIVES_HELP
        directives = DIRECTIVES_HELP
    return _prompt("tester").replace("{checks}", "\n\n".join(groups)).replace("{directives}", directives)


def _finish_tool(agent: Agent, description: str = "Call when the task is complete.") -> Tool:
    def handler(inp: dict) -> str:
        agent.finish(inp["summary"])
        return "Done."
    return Tool("finish", description, obj({"summary": {"type": "string"}}, ["summary"]), handler)


# ---------------- Mapper ----------------

def run_mapper(ctx: ScanContext, llm: LLM, base_map: dict | None = None) -> dict:
    agent = Agent("mapper", _prompt("mapper"), [], llm, ctx.trace, finish_tool="submit_app_map")

    def submit(inp: dict) -> str:
        agent.finish(inp["app_map"])
        return "App map recorded."

    agent.tools = file_tools(ctx.repo_dir) + [
        Tool("submit_app_map", "Submit the finished app map.",
             obj({"app_map": {"type": "object", "description": "The app map, with the fields listed in your instructions."}},
                 ["app_map"]),
             submit),
    ]
    task = "Map this repository. The repository root is the current folder for every file tool."
    if base_map:
        task += (
            "\n\nProofPR's static analysis already found the following. Check it, correct anything wrong, "
            "and fill in what it could not know (auth flow, test accounts, purposes of routes):\n```json\n"
            + json.dumps(base_map, indent=2)[:20000] + "\n```"
        )
    try:
        result = agent.run(task)
    except BudgetExceeded:
        raise
    except Exception as e:  # a failed Mapper must not stop the scan: static analysis is the fallback
        ctx.trace.write("mapper_error", error=f"{type(e).__name__}: {e}")
        return {}
    return result.result if result.status == "done" and isinstance(result.result, dict) else {}


# ---------------- Tester ----------------

def run_tester(ctx: ScanContext, llm: LLM) -> AgentResult:
    agent = Agent("tester", tester_prompt(ctx), [], llm, ctx.trace)
    check_ids = [c.id for p in ctx.packs for c in p.checks] + ["other"]

    def register_smoke_test(inp: dict) -> str:
        name = inp["name"]
        verdict, output = run_test(ctx, name)
        if verdict != "passed":
            raise ToolError(f"Not registered: the smoke test is {verdict.upper()}. Smoke tests must pass on the current app.\n{output[-4000:]}")
        if name not in ctx.smoke_tests:
            ctx.smoke_tests.append(name)
        return f"Registered smoke test `{name}`."

    def report_finding(inp: dict) -> str:
        name = inp["proof_test"]
        if any(f.proof_test == name for f in ctx.findings):
            raise ToolError("That proof test already backs a finding. One finding per root cause.")
        outputs = []
        for _ in range(2):
            verdict, output = run_test(ctx, name)
            if verdict != "failed":
                why = "it PASSED on the current app, so it proves nothing" if verdict == "passed" else "the test itself is BROKEN"
                raise ToolError(f"Not recorded: {why}.\n{output[-4000:]}")
            outputs.append(output)
        finding = Finding(
            id=f"F{len(ctx.findings) + 1}",
            check=inp["check"],
            title=inp["title"],
            severity=inp["severity"],
            location=inp["location"],
            explanation=inp["explanation"],
            technical_details=inp["technical_details"],
            proof_test=name,
            pack=pack_of(inp["check"], ctx.packs),
            proof_output=outputs[0],
        )
        ctx.findings.append(finding)
        ctx.trace.log(f"  proven {finding.id} [{finding.severity}] {finding.title}")
        return f"Recorded as {finding.id}: proven (failed twice on a fresh app)."

    extra = []
    if any(p.tester_tools for p in ctx.packs):
        from .stress_tools import stress_tools
        extra = stress_tools(ctx)
    agent.tools = file_tools(ctx.repo_dir) + app_tools(ctx) + proof_tools(ctx) + extra + [
        Tool("register_smoke_test", "Register a saved test as a smoke test. It must pass on the current app.",
             obj({"name": {"type": "string"}}, ["name"]), register_smoke_test),
        Tool("report_finding", "Report a proven problem. The harness reruns the proof test twice and records it only if it fails both times.",
             obj({
                 "check": {"type": "string", "enum": check_ids},
                 "title": {"type": "string", "description": "Short title, e.g. 'Any user can read other users' notes'."},
                 "severity": {"type": "string", "enum": SEVERITIES},
                 "location": {"type": "string", "description": "File and route, e.g. server.js GET /api/notes/:id"},
                 "explanation": {"type": "string", "description": "1-3 plain sentences for a non-technical founder."},
                 "technical_details": {"type": "string"},
                 "proof_test": {"type": "string", "description": "Name of the saved proof test."},
             }, ["check", "title", "severity", "location", "explanation", "technical_details", "proof_test"]),
             report_finding),
        _finish_tool(agent, "Call when every check has been investigated."),
    ]

    host = ctx.sandbox.host_url if ctx.sandbox else ""
    def local(text: str) -> str:  # tests reach the app at BASE_URL, so show paths, not host-side URLs
        return text.replace(host, "") if host else text
    scripts = [{**s, "url": local(s["url"])} for s in ctx.explorer.get("scripts", [])]
    pages = [{**p, "url": local(p.get("url", ""))} for p in ctx.explorer.get("pages", [])]
    leads = "\n".join(f"- `{h.check}` at {local(h.where)}: {h.evidence}" for h in ctx.hints) or "(none)"
    task = "\n\n".join([
        "Test this app. It is running now inside the sandbox.",
        "## App map\n```json\n" + json.dumps(ctx.app_map, indent=2)[:30000] + "\n```",
        "## Leads from deterministic checks (confirm or discard each)\n" + leads,
        "## Explorer report (headless browser crawl; paths are relative to BASE_URL)\n```json\n"
        + json.dumps(pages, indent=2)[:15000] + "\n```",
        "## JavaScript the browser downloads\n" + "\n\n".join(
            f"### {s['url']}\n```js\n{s['content']}\n```" for s in scripts
        )[:80000],
    ])
    return agent.run(task)


# ---------------- Fixer ----------------

def run_fixer(ctx: ScanContext, llm: LLM, finding: Finding, attempt: int, feedback: str) -> AgentResult:
    agent = Agent(f"fixer-{finding.id}-a{attempt}", _prompt("fixer"), [], llm, ctx.trace)

    def rebuild_and_test(inp: dict) -> str:
        ok, log = ctx.sandbox.build()
        if not ok:
            return "BUILD FAILED\n" + log[-6000:]
        parts = []
        verdict, output = run_test(ctx, finding.proof_test)
        parts.append(f"proof test `{finding.proof_test}`: {verdict.upper()}" + ("" if verdict == "passed" else f"\n{output[-5000:]}"))
        for smoke in ctx.smoke_tests:
            v, out = run_test(ctx, smoke)
            parts.append(f"smoke test `{smoke}`: {v.upper()}" + ("" if v == "passed" else f"\n{out[-3000:]}"))
        return "\n\n".join(parts)

    agent.tools = file_tools(ctx.repo_dir, writable=True) + app_tools(ctx) + [
        shell_tool(ctx),
        Tool("rebuild_and_test", "Rebuild the app from the repo and run the proof test and all smoke tests on a fresh copy.",
             obj({}), rebuild_and_test),
        _finish_tool(agent, "Call when the proof test and smoke tests pass. The summary goes in the PR."),
    ]

    proof_code = (ctx.proofs_dir / test_file(finding.proof_test)).read_text(encoding="utf-8")
    sections = [
        f"Fix finding {finding.id}: {finding.title} (severity {finding.severity}).",
        f"## Where\n{finding.location}",
        f"## Explanation\n{finding.explanation}",
        f"## Technical details\n{finding.technical_details}",
        f"## Proof test `{finding.proof_test}` (it fails now; you cannot edit it)\n```python\n{proof_code}\n```",
        f"## Its failing output\n```\n{finding.proof_output[-4000:]}\n```",
        f"## Smoke tests that must keep passing\n{', '.join(ctx.smoke_tests) or '(none)'}",
        "## App map\n```json\n" + json.dumps(ctx.app_map, indent=2)[:20000] + "\n```",
    ]
    if feedback:
        sections.append(f"## Feedback from attempt {attempt - 1} (this attempt starts from a clean repo)\n{feedback}")
    return agent.run("\n\n".join(sections))


# ---------------- Verifier ----------------

def run_verifier(ctx: ScanContext, llm: LLM, finding: Finding, diff: str, checks: str) -> tuple[bool, str]:
    agent = Agent(f"verifier-{finding.id}", _prompt("verifier"), [], llm, ctx.trace, finish_tool="verdict")

    def verdict(inp: dict) -> str:
        agent.finish((inp["accept"], inp["reason"]))
        return "Verdict recorded."

    agent.tools = file_tools(ctx.repo_dir) + [
        Tool("verdict", "Accept or reject the fix.",
             obj({"accept": {"type": "boolean"}, "reason": {"type": "string"}}, ["accept", "reason"]), verdict),
    ]
    proof_code = (ctx.proofs_dir / test_file(finding.proof_test)).read_text(encoding="utf-8")
    task = "\n\n".join([
        f"Review the fix for finding {finding.id}: {finding.title} (severity {finding.severity}).",
        f"## Explanation\n{finding.explanation}",
        f"## Technical details\n{finding.technical_details}",
        f"## Proof test\n```python\n{proof_code}\n```",
        f"## The diff\n```diff\n{diff[:40000]}\n```",
        f"## Harness results\n{checks}",
    ])
    result = agent.run(task)
    if result.status != "done":
        return False, f"The verifier did not reach a verdict ({result.status}: {result.detail[:300]})"
    accept, reason = result.result
    return bool(accept), reason
