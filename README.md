# ProofPR

**Every PR comes with proof.** ProofPR is an AI agent harness that runs a vibe-coded web app in a Docker sandbox, proves its bugs with failing tests, fixes them, proves the fixes, and opens a pull request with the evidence.

It checks far more than security: APIs, scaling (load balancers, load, slow third parties), background jobs, databases (including Supabase Row Level Security and Firebase rules) and operations, and gives every app a Production Readiness Score.

## How it works

```
Connect → Map → Boot → Hunt → Prove → Fix → Verify → Publish
```

1. **Map** the repo (static analysis + a Mapper agent).
2. **Boot** it in Docker, with Postgres/MySQL/Mongo/Redis and a controllable third-party stub when needed.
3. **Hunt**: a headless browser crawls the app; deterministic checks produce leads.
4. **Prove**: the Tester agent writes a test that fails on today's app. The harness reruns it twice on a fresh app; unproven suspects are never reported.
5. **Fix**: the Fixer agent makes the smallest patch.
6. **Verify**: the harness rebuilds and reruns the proof (twice), the smoke tests, earlier fixes and a browser crawl; then a separate Verifier agent reviews the diff. Rejected attempts are rolled back and retried with feedback.
7. **Publish**: one commit per fix, the proof tests added to `proofpr-tests/`, and a PR with before/after evidence.

The agent loop is our own harness on the Claude Messages API (no agent framework). Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start (Windows, macOS or Linux)

Needs Python 3.12, Docker running, Git, and the GitHub CLI (`gh auth login`).

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt        # macOS/Linux: .venv/bin/pip
.venv/Scripts/python -m playwright install chromium
```

| Command | What it does | Needs an API key |
| --- | --- | --- |
| `python -m proofpr doctor` | Checks Docker, git, gh, Playwright and the key | — |
| `python -m proofpr demo` | Offline demo: a scripted replay of a full scan of the bundled demo app (real Docker, tests and git) | No |
| `python -m proofpr scan <github-url>` | Full scan; opens a PR. Options: `--via api|cli`, `--max-cost 10`, `--retries 3`, `--effort high` (`max` = deep mode), `--no-pr`, `--no-fix` | API key or the claude CLI |
| `python -m proofpr serve` | Dashboard, scan queue and GitHub webhooks at http://127.0.0.1:8765 | For scans |
| `python -m bench.run validate` | Checks every planted benchmark bug is real, and what deterministic checks catch | No |
| `python -m bench.run scan` | Benchmark scans, scored against independent truth tests | Yes |
| `python -m study.baselines static --apps` | Semgrep + Gitleaks baseline on the benchmark | No |

**Model backend.** ProofPR runs its agents either through the Anthropic API or through the Claude Code CLI:

- **API key:** `setx ANTHROPIC_API_KEY "<your key>"`, then open a new terminal.
- **No key: the Claude Code CLI bridge** (`--via cli`, chosen automatically when no key is set). Each agent turn is a `claude -p` call on the user's logged-in Claude Code. It returns structured tool calls (`--json-schema`) on a resumed session, and our harness runs them in the sandbox. The CLI runs with no built-in tools (`--tools ""`), in safe mode, with no MCP servers and in an empty folder, so it can only think and answer.

Build the dashboard once: `cd dashboard && npm install && npm run build`.

## Safety

- Every line of the target app runs inside Docker with CPU, memory and process limits and no privileges; ports are published only to 127.0.0.1.
- Scan only repositories you own or are authorised to test. Dynamic tests hit only the sandboxed copy, never a live site.
- Agents cannot push or call GitHub; only the publisher opens PRs, on a new branch. A human always merges.
- The only hard stop is a spending cap you set per scan; a loop detector restarts agents that repeat themselves.

## Repository layout

| Path | Contents |
| --- | --- |
| `proofpr/harness/` | Agent loop, tools, guardrails, trace recorder, role prompts |
| `proofpr/packs/` | Checker packs: security, api, ops, scale, jobs, database |
| `proofpr/sandbox/` | Docker sandbox, generated Dockerfiles, services, load balancer, stub, load generator |
| `proofpr/server/` | FastAPI server, job queue, GitHub App |
| `dashboard/` | React dashboard |
| `demo-app/` | QuickNotes, the demo target with 5 planted bugs |
| `bench/` | Seeded-bug benchmark: 6 apps, truth tests, runner, results |
| `study/` | 100-repo study tooling: discovery, runner, baselines, metrics |
| `docs/` | Architecture, phase plans, status, report drafts |
| `tests/` | Unit, wire (mock API) and end-to-end (Docker) tests |

## Tests

```bash
python -m pytest                  # fast: harness, packs, server, mock-API wire test
python -m pytest -m docker         # end-to-end scan in Docker with a scripted model
python -m pytest -m cli            # the Claude Code CLI bridge against the real CLI
```
