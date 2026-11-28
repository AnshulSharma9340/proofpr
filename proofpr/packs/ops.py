"""Operations pack: configuration findings proven from the repo itself."""

from __future__ import annotations

import re

from .base import Advisory, Pack

LOGGING = ("pino", "winston", "morgan", "bunyan", "log4js", "loglevel", "consola", "signale")
ERROR_TRACKING = ("@sentry/", "bugsnag", "@bugsnag/", "rollbar", "@highlight-run/", "@honeybadger-io/", "newrelic", "dd-trace", "@opentelemetry/")


class OpsPack(Pack):
    def __init__(self) -> None:
        super().__init__("ops", "Operations")

    def advisories(self, facts) -> list[Advisory]:
        if facts.language not in ("javascript", "typescript", "python"):
            return []
        out: list[Advisory] = []
        files = facts.files

        health = [r for r in facts.routes if re.search(r"health|healthz|ready|live|status|ping", r["path"], re.I)]
        has_next_api_health = any(re.search(r"(api/)?(health|status)(/route)?\.(js|ts)$", f) for f in files)
        if not health and not has_next_api_health and facts.framework not in ("vite",):
            out.append(Advisory(
                "no_health_check", "ops", "No health check endpoint", "low", "server routes",
                "Hosting platforms and load balancers can't tell whether the app is alive, so a crashed server keeps getting traffic.",
                f"none of the {len(facts.routes)} routes found looks like /health or /status",
                "Add a GET /health route that returns 200 when the app and its database are reachable.",
            ))

        if facts.language != "python" and not any(facts.has_dep(d) for d in LOGGING) and facts.framework != "vite":
            out.append(Advisory(
                "no_logging", "ops", "No structured logging", "low", "package.json",
                "When something breaks in production there will be little record of what happened.",
                "no logging library (pino, winston, morgan...) in package.json",
                "Add a logger such as pino and log every request and every error.",
            ))

        if facts.language != "python" and not any(
            facts.has_dep(d) if not d.endswith("/") else any(k.startswith(d) for k in facts.all_deps()) for d in ERROR_TRACKING
        ):
            out.append(Advisory(
                "no_error_tracking", "ops", "No error tracking", "low", "package.json",
                "Errors your users hit are invisible to you unless they complain.",
                "no error-tracking SDK (Sentry, Bugsnag, Rollbar...) in package.json",
                "Add an error tracker (e.g. Sentry's free tier) on both server and client.",
            ))

        test_files = [f for f in files if re.search(r"(\.|_)(test|spec)\.(js|jsx|ts|tsx|py)$|(^|/)__tests__/|(^|/)tests?/", f)]
        test_script = facts.scripts.get("test", "")
        if not test_files and (not test_script or "no test specified" in test_script):
            out.append(Advisory(
                "no_tests", "ops", "No automated tests", "medium", "repository",
                "Every change can silently break something that used to work, and nobody finds out until users do.",
                "no *.test.* / *.spec.* / __tests__ files and no real `test` script",
                "Start with a few tests for login and your main money or data flows (ProofPR's proof tests are a start).",
            ))

        if not any(f.startswith(".github/workflows/") or f in (".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "bitbucket-pipelines.yml") for f in files):
            out.append(Advisory(
                "no_ci", "ops", "No CI pipeline", "low", "repository",
                "Nothing checks a change automatically before it reaches users.",
                "no .github/workflows, GitLab, CircleCI or similar config",
                "Add a GitHub Actions workflow that installs, builds and runs the tests on every push.",
            ))

        if facts.env_vars and not any(f.startswith(".env.") and re.search(r"example|sample|template", f) for f in files):
            out.append(Advisory(
                "env_not_documented", "ops", "Environment variables are not documented", "low", "repository",
                "A new deployment or teammate can't know which settings the app needs, so it fails in confusing ways.",
                f"the code reads {len(facts.env_vars)} env vars ({', '.join(facts.env_vars[:8])}) but there is no .env.example",
                "Add a .env.example listing every variable with a safe placeholder value.",
            ))
        return out
