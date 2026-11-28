"""Proof and smoke tests: written by agents, run only in the runner container."""

from __future__ import annotations

import re

from . import Tool, ToolError, obj
from ...context import ScanContext

NAME_RE = re.compile(r"^[a-z0-9_]{3,60}$")

# A failing test only proves a bug when it fails on an assertion or because the app
# could not answer (crash, hang). A NameError in the test itself proves nothing.
FAILURE_MARKERS = (
    "AssertionError",
    "assert ",
    "Failed:",
    "ConnectError",
    "ConnectTimeout",
    "ReadTimeout",
    "ReadError",
    "RemoteProtocolError",
    "WriteError",
)


def test_file(name: str) -> str:
    return f"test_{name}.py"


def classify(code: int, output: str) -> str:
    """passed | failed (a real, behavioural failure) | broken (the test itself is wrong)."""
    if code == 0:
        return "passed"
    if code == 1 and any(marker in output for marker in FAILURE_MARKERS):
        return "failed"
    return "broken"


def run_test(ctx: ScanContext, name: str) -> tuple[str, str]:
    """Run a test against a freshly started app, honouring its `# proofpr:` directives.
    Returns (classification, output)."""
    file = test_file(name)
    if not (ctx.proofs_dir / file).exists():
        raise ToolError(f"No test named `{name}`. Write it first.")
    sb = ctx.sandbox
    directives = sb.directives_of(file)
    sb.apply_directives(directives)
    try:
        if not sb.fresh_app():
            raise ToolError("The app did not start. Check get_app_logs.")
        sb.after_start_directives(directives)
        if directives.get("restart_between") == "true":
            # Two phases: tests named *setup* run first, then the app restarts, then the rest run.
            sb.clear_shared()
            code1, out1 = sb.run_pytest(file, extra=["-k", "setup"])
            sb.restart_app()
            code2, out2 = sb.run_pytest(file, extra=["-k", "not setup"])
            code = code1 if code1 not in (0, 5) else code2
            output = f"--- before the restart ---\n{out1}\n--- after the restart ---\n{out2}"
        else:
            code, output = sb.run_pytest(file)
        if sb.ensure_running():
            output += "\n[harness] The app process crashed during this test (crash log saved)."
    finally:
        if directives:
            sb.reset_directives()
    if directives:
        output = f"[harness] ran with {', '.join(f'{k}={v}' for k, v in directives.items())}\n" + output
    return classify(code, output), output


def proof_tools(ctx: ScanContext) -> list[Tool]:
    def write_test(inp: dict) -> str:
        name = inp["name"]
        if not NAME_RE.match(name):
            raise ToolError("name must be 3-60 characters of a-z, 0-9 and _.")
        path = ctx.proofs_dir / test_file(name)
        path.write_text(inp["code"], encoding="utf-8")
        return f"Saved {test_file(name)}. Run it with run_test."

    def run(inp: dict) -> str:
        verdict, output = run_test(ctx, inp["name"])
        label = {
            "passed": "PASSED",
            "failed": "FAILED (a real failure: assertion or the app could not answer)",
            "broken": "BROKEN (the test itself errored; fix the test)",
        }[verdict]
        return f"RESULT: {label}\n\n{output[-15000:]}"

    return [
        Tool(
            "write_test",
            "Save a pytest file (Python, httpx) under a short name. It runs against the app at os.environ['BASE_URL']. "
            "Saving again under the same name replaces it.",
            obj({
                "name": {"type": "string", "description": "Short snake_case name, e.g. idor_notes or smoke_login."},
                "code": {"type": "string", "description": "The full Python test file."},
            }, ["name", "code"]),
            write_test,
        ),
        Tool(
            "run_test",
            "Run a saved test against a freshly restarted copy of the app. Shows PASSED, FAILED or BROKEN with output.",
            obj({"name": {"type": "string"}}, ["name"]),
            run,
        ),
    ]
