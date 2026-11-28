"""Phase 2 tools for the Tester: load tests, replicas behind a load balancer, a controllable
third-party stub, and app restarts. Proof tests declare the conditions they need with
`# proofpr:` directives so the harness can recreate them on every rerun."""

from __future__ import annotations

import json

from .context import ScanContext
from .harness.tools import Tool, ToolError, obj

DIRECTIVES_HELP = """
## Stress conditions (directives)

Some problems only appear under special conditions. Put these comment lines at the top of a proof test and the
harness recreates the condition every time the test runs (including when the fix is verified):

- `# proofpr: replicas=2` runs 2 copies of the app behind an nginx load balancer (round robin); `BASE_URL` points
  at the load balancer. Use it to prove state kept in one server's memory or disk (sessions, uploads, rate-limit
  counters, caches) breaks with more than one server.
- `# proofpr: dependency_delay_ms=8000` makes every third-party call (any URL env var points at the stub) answer
  after 8 seconds. Use it to prove missing timeouts: the app's own endpoint should fail fast or degrade, not hang.
- `# proofpr: dependency_status=503` makes the third party fail. Use it to prove the app crashes or corrupts data
  when a dependency is down.

- `# proofpr: database_down=true` stops the app's database (Postgres, MySQL, MongoDB, Redis) after the app starts.
  Use it to prove the app crashes, hangs, or leaks internals instead of answering a clean 503 when its database is
  unavailable. The database comes back automatically after the test.
- `# proofpr: restart_between=true` runs the test file in two phases: tests whose names contain `setup` run first,
  then the app process restarts (memory is wiped, files and databases survive), then the remaining tests run. Use it
  to prove that sessions, carts, uploads or scheduled jobs kept only in memory are lost on every deploy or crash.
  The phases run in separate processes: save what the second phase needs (cookies, tokens, ids) as a file in the
  writable `/shared` folder.

`STUB_URL` (in the test environment) is the stub itself: `GET {STUB_URL}/__proofpr/log` lists what the app sent to
third parties, which can prove secrets or personal data leaking to them.

For load problems, explore first with `load_test`, then write a proof test that sends the concurrent load itself
(threads or asyncio with httpx) and asserts a reasonable bound, with generous margins.
"""


def stress_tools(ctx: ScanContext) -> list[Tool]:
    sb = ctx.sandbox

    def load_test(inp: dict) -> str:
        steps = inp.get("steps", "5,10,25,50,100")
        report = sb.load_test(inp.get("method", "GET"), inp["path"], inp.get("body", ""), inp.get("headers", {}),
                              steps, float(inp.get("seconds", 5)))
        breaking = next((r for r in report if r.get("error_rate", 0) > 0.05 or r.get("p95_ms", 0) > 2000), None)
        verdict = (f"Breaks at about {breaking['users']} concurrent users." if breaking
                   else "No breaking point within these steps.")
        return verdict + "\n" + json.dumps(report, indent=2)

    def scale_app(inp: dict) -> str:
        n = inp["replicas"]
        if not 1 <= n <= 4:
            raise ToolError("replicas must be 1 to 4")
        sb.replicas = n
        if not sb.fresh_app():
            raise ToolError("The app did not start with that many replicas. Check get_app_logs.")
        return f"Running {n} replica(s); http_request now goes through {'the load balancer' if n > 1 else 'the single app'}."

    def set_dependency(inp: dict) -> str:
        state = sb.stub(delay_ms=inp.get("delay_ms", 0), status=inp.get("status", 200))
        return f"Third-party stub now answers after {state['delay_ms']} ms with HTTP {state['status']}."

    def restart_app(inp: dict) -> str:
        sb.restart_app()
        return "Restarted every replica (in-memory state is gone; files and databases survive)."

    return [
        Tool("load_test", "Ramp concurrent users against one endpoint and report requests/s, p50/p95 latency and "
                          "error rate per step.",
             obj({
                 "path": {"type": "string"},
                 "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
                 "body": {"type": "string", "description": "JSON body as a string."},
                 "headers": {"type": "object"},
                 "steps": {"type": "string", "description": "Comma-separated user counts. Default 5,10,25,50,100."},
                 "seconds": {"type": "number", "description": "Seconds per step. Default 5."},
             }, ["path"]), load_test),
        Tool("scale_app", "Run 1-4 replicas of the app (more than 1 puts an nginx load balancer in front).",
             obj({"replicas": {"type": "integer"}}, ["replicas"]), scale_app),
        Tool("set_dependency", "Make the third-party stub slow or failing, to explore timeout and error handling.",
             obj({"delay_ms": {"type": "integer"}, "status": {"type": "integer"}}), set_dependency),
        Tool("restart_app", "Restart the app process(es) without recreating them.", obj({}), restart_app),
    ]
