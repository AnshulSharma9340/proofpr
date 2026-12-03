<p align="center">
  <img src="docs/assets/banner.svg" alt="ProofPR: every PR comes with proof" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2dd4bf?style=flat-square"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="Docker sandbox" src="https://img.shields.io/badge/sandbox-Docker-2496ED?style=flat-square&logo=docker&logoColor=white">
  <img alt="Agents on Claude" src="https://img.shields.io/badge/agents-Claude-D97757?style=flat-square&logo=anthropic&logoColor=white">
  <img alt="Dashboard: React" src="https://img.shields.io/badge/dashboard-React-61DAFB?style=flat-square&logo=react&logoColor=black">
  <img alt="Server: FastAPI" src="https://img.shields.io/badge/server-FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
</p>

<p align="center">
  <b>ProofPR runs your vibe-coded web app in a sandbox, proves each bug with a failing test, fixes it,<br>
  proves the fix, and opens a pull request with the evidence. Nothing is reported until it is proven.</b>
</p>

<p align="center">
  <a href="#how-it-works">How it works</a> ·
  <a href="#results">Results</a> ·
  <a href="#what-it-checks">What it checks</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="https://github.com/AnshulSharma9340/proofpr-demo-app/pull/1">See a real PR</a>
</p>

<br>

<p align="center">
  <img src="docs/assets/scan-terminal.svg" alt="ProofPR scanning the demo app: 10 proven problems, 9 fixed and verified, readiness 58 to 91, pull request opened" width="92%">
</p>

## Why

AI app builders make it easy to ship a web app in a weekend. Many of those apps then break in production: an admin key sits in the browser bundle, any user can read anyone's data, a double click charges twice, logins break as soon as a second server starts.

The usual tools don't catch this well:

- **Static scanners** read code and miss runtime bugs. On our benchmark, Semgrep and Gitleaks flagged **2 of 22** planted bugs.
- **LLM code reviewers** flag a lot but prove nothing. The same model, reading the code with no runtime, flagged all 22 planted bugs among **66 claims, and none of the 66 came with a proof**. The developer still has to work out which claims are real.

ProofPR only speaks when it has evidence. Every finding is a test that **fails on today's app**, and every fix ships with that same test **passing**.

## What you get

One pull request with one commit per fix. The proof tests are added to `proofpr-tests/`, and the PR description has the before and after evidence. The dashboard shows the same scan in more detail:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/scan-overview-dark.png">
    <img src="docs/assets/scan-overview-light.png" alt="ProofPR dashboard: 10 proven problems, 9 fixed, readiness 58 to 91, scores per category" width="92%">
  </picture>
</p>

This is a real scan of [`proofpr-demo-app`](https://github.com/AnshulSharma9340/proofpr-demo-app), and the pull request it opened is [here](https://github.com/AnshulSharma9340/proofpr-demo-app/pull/1).

### What a proof looks like

The Tester agent wrote this test against the running app. It reads the JavaScript served to every visitor, takes the admin key it finds there, and tries it:

```python
# proofpr-tests/test_leaked_admin_key.py, written by the Tester agent
def test_browser_js_does_not_grant_admin_access():
    js = httpx.get(BASE + "/app.js", timeout=10).text
    keys = re.findall(r"ADMIN[A-Z_]*KEY\s*=\s*['\"]([^'\"]+)['\"]", js)
    for key in keys:
        r = httpx.get(BASE + "/api/admin/users", headers={"x-admin-key": key}, timeout=10)
        assert r.status_code in (401, 403), (
            f"Key '{key[:8]}...' taken from the public /app.js opened /api/admin/users "
            f"(HTTP {r.status_code}), exposing {len(r.json()) if r.status_code == 200 else '?'} user records")
```

```diff
  Before the fix: the harness runs it twice on a fresh copy of the app
- E   AssertionError: Key 'demo_adm...' taken from the public /app.js opened /api/admin/users (HTTP 200), exposing 2 user records
- 1 failed

  After the fix: the same test, unchanged
+ PASSED test_leaked_admin_key.py::test_browser_js_does_not_grant_admin_access
+ 1 passed in 0.09s
```

If the Tester can't make a test fail, the suspicion is dropped. It never reaches the report.

## How it works

```mermaid
flowchart TB
    subgraph run["1 · Understand and run the app"]
        direction LR
        A["Connect<br/>clone the repo"] --> B["Map<br/>static analysis<br/>+ Mapper agent"] --> C["Boot<br/>Docker sandbox<br/>+ databases, stubs"] --> D["Hunt<br/>browser crawl<br/>+ deterministic leads"]
    end
    subgraph proof["2 · Prove, fix, verify, publish"]
        direction LR
        E{{"Prove<br/>Tester agent writes<br/>a failing test"}} -->|"fails twice<br/>on a fresh app"| F["Fix<br/>Fixer agent<br/>smallest patch"]
        F --> G{{"Verify<br/>harness checks<br/>+ Verifier agent"}}
        G -->|"rejected: roll back,<br/>retry with feedback"| F
        G -->|"accepted"| H["Publish<br/>one commit per fix<br/>+ proof tests + PR"]
        E -.->|"can't prove it"| X["Dropped<br/>never reported"]
    end
    run --> proof
```

| Stage | What happens |
| --- | --- |
| **Map** | Static analysis finds the framework, routes, env vars and data stores; a Mapper agent fills in the rest. |
| **Boot** | The app runs in Docker with CPU, memory and process limits. When the app needs them, the harness adds Postgres, MySQL, Mongo, Redis, a controllable third-party stub, or several replicas behind nginx. |
| **Hunt** | A headless browser crawls the app and records the console errors, failed requests and screenshots. Checker packs turn the code and the crawl into leads. |
| **Prove** | The Tester agent turns leads into tests that fail on today's app. The harness reruns each one twice on a fresh app. Flaky or unproven suspects are dropped. |
| **Fix** | The Fixer agent makes the smallest patch, inside a shell where `.git` is read-only. |
| **Verify** | The harness rebuilds the app and reruns the proof (twice), the smoke tests, every earlier fix and a browser crawl. Then a **separate Verifier agent** reviews the diff on its merits. A rejected attempt is rolled back and retried with the feedback. |
| **Publish** | One commit per fix, the proof tests and a PR with the evidence, on a new branch. A human always merges. |

The agent loop is our own harness on the Claude Messages API, with no agent framework: tool calling, adaptive thinking, prompt caching, streaming, cost accounting, a loop detector and a trace of every step. Details: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

<details>
<summary><b>Agent timeline</b>: every model call, tool call and its cost, replayable step by step</summary>
<br>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/agent-timeline-dark.png">
  <img src="docs/assets/agent-timeline-light.png" alt="Agent timeline in the dashboard: cost per agent and each step of the scan" width="100%">
</picture>
</details>

## Results

<table align="center">
  <tr>
    <td align="center" width="25%"><h3>10 → 9</h3>proven → fixed<br>on the demo app</td>
    <td align="center" width="25%"><h3>58 → 91</h3>readiness score<br>on the demo app</td>
    <td align="center" width="25%"><h3>18 / 18</h3>bugs found and fixed<br>4 of 7 benchmark apps</td>
    <td align="center" width="25%"><h3>2 / 22</h3>caught by<br>Semgrep + Gitleaks</td>
  </tr>
</table>

**Demo app.** The scan found all 5 planted bugs and 5 more real ones: plain-text passwords, negative quantities, stack traces in error pages, sessions lost behind a load balancer, and no paging. It fixed 9 of the 10. The Verifier rejected all three fixes for the load-balancer problem, so ProofPR reported it instead of shipping a weak fix. One run took 34 minutes, and a resume (`proofpr resume --retry-unfixed`) took 12 more. Model usage cost $20.65 at API prices.

**Seeded-bug benchmark.** It has seven apps: six with planted bugs and one carefully written control app. Each planted bug has an independent truth test that we wrote, not ProofPR's agents. All 7 apps boot in the sandbox, and all 22 planted bugs are confirmed present. Full scans have run on 4 of the 7 apps so far; that run stopped early when the machine ran low on memory.

| App | Stack | Found | Really fixed (truth tests pass) | Score | Cost |
| --- | --- | --- | --- | --- | --- |
| quicknotes | Express | 5/5 | 5/5 | 62 → 95 | $6.14 |
| shopfast | Express, no Dockerfile | 6/6 | 6/6 | 57 → 94 | $9.37 |
| scaleboard | Express + sessions, replicas, slow third parties | 3/3 | 3/3 | 61 → 92 | $40.84 |
| pgtasks | Express + Postgres, database outage | 4/4 | 4/4 | 65 → 93 | $27.20 |
| nextnotes, vitestore, cleanapp | Next.js, Vite + Supabase, control | *pending* | | | |

ProofPR also proved extra problems that were not planted, such as plain-text passwords and missing rate limits. These are listed for review in [`bench/results/`](bench/results/).

**Against the baselines** (same 22 planted bugs):

| | Semgrep + Gitleaks | LLM reviewer (same model, no runtime) | ProofPR |
| --- | :---: | :---: | :---: |
| Planted bugs flagged | 2 / 22 | 22 / 22 | 18 / 18 so far |
| Findings that come with a failing test | 0 | 0 | **all of them** |
| Claims the developer must triage | 11 | 66 | only proven ones |
| Fixes checked by independent truth tests | — | — | **18 / 18** |

Details: [`bench/results/SUMMARY.md`](bench/results/SUMMARY.md) · [`study/baselines/SUMMARY.md`](study/baselines/SUMMARY.md)

## What it checks

Six checker packs, each scored out of 100 in the Production Readiness Score:

| Pack | Examples |
| --- | --- |
| **Security** | Secrets in the browser bundle, committed `.env` files and secrets in git history, API routes without auth, reading other users' data (IDOR), no rate limit on login and signup, open CORS, plain-text passwords, SQL injection, Supabase service-role keys in the client, invented or malicious npm packages |
| **API** | Crashes on bad input, missing validation and wrong status codes, stack traces in error pages, no pagination, double submits on create and payment endpoints, unverified webhooks |
| **Scale** | Sessions or files lost behind a load balancer (2+ replicas behind nginx), the user count where the app breaks under load, hangs when a third party is slow, crashes when it fails |
| **Jobs** | Scheduled jobs running inside the web server, race conditions on stock, coupons and balances (many identical requests at once) |
| **Database** | Behaviour during a database outage, queries that load everything, N+1 queries, missing foreign-key indexes, no migrations, Supabase tables without Row Level Security, open Firebase rules |
| **Operations** | No tests, no CI, no logging, no error tracking, no health check, env vars not documented |

Packs are plugins. See [`CONTRIBUTING.md`](CONTRIBUTING.md) to add your own.

## Quick start

Needs Python 3.12, Docker running, Git and the GitHub CLI (`gh auth login`). Works on Windows, macOS and Linux.

```bash
git clone https://github.com/AnshulSharma9340/proofpr && cd proofpr
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt        # macOS/Linux: .venv/bin/pip
.venv/Scripts/python -m playwright install chromium
```

Try it with no API key and no cost. The offline demo replays a scripted scan of the bundled demo app. The agents' turns are pre-written, but Docker, the tests and git are all real:

```bash
python -m proofpr doctor     # checks Docker, git, gh, Playwright and the model backend
python -m proofpr demo       # 3 bugs proven and fixed, score 80 -> 95
```

Scan your own repo:

```bash
python -m proofpr scan https://github.com/you/your-app --max-cost 10
```

<details>
<summary><b>All commands and options</b></summary>
<br>

| Command | What it does | Needs a model |
| --- | --- | :---: |
| `python -m proofpr doctor` | Checks Docker, git, gh, Playwright and the model backend | — |
| `python -m proofpr demo` | Offline scripted replay of a full scan of the bundled demo app | No |
| `python -m proofpr scan <github-url>` | Full scan; opens a PR | Yes |
| `python -m proofpr resume <scan_id>` | Continues an interrupted scan from its checkpoint; `--retry-unfixed` retries findings earlier attempts gave up on | Yes |
| `python -m proofpr serve` | Dashboard, scan queue and GitHub webhooks at http://127.0.0.1:8765 | For scans |
| `python -m bench.run validate` | Checks every planted benchmark bug is real, and what deterministic checks catch | No |
| `python -m bench.run scan` | Benchmark scans, scored against independent truth tests | Yes |
| `python -m study.baselines static --apps` | Semgrep + Gitleaks baseline on the benchmark | No |

`scan` options: `--max-cost 10` (spending cap in USD), `--retries 3`, `--effort high` (`max` = deep mode), `--packs security,api`, `--no-pr`, `--no-fix`, `--keep`, `--via api|cli|auto`, `--github-account <login>` (push and open the PR as another logged-in gh account without switching gh), `--no-verifier` (ablation only).

Build the dashboard once before `serve`: `cd dashboard && npm install && npm run build`.
</details>

<details>
<summary><b>Model backend: API key or the Claude Code CLI</b></summary>
<br>

- **API key:** set `ANTHROPIC_API_KEY` (Windows: `setx ANTHROPIC_API_KEY "<your key>"`, then open a new terminal).
- **No key: the Claude Code CLI bridge** (`--via cli`, chosen automatically when no key is set). Each agent turn is a `claude -p` call on your logged-in Claude Code. It returns structured tool calls (`--json-schema`) on a resumed session, and the harness runs them in the sandbox. The CLI runs with no built-in tools (`--tools ""`), in safe mode, with no MCP servers and in an empty folder, so it can only think and answer.
</details>

## Safety

- Every line of the target app runs inside Docker with CPU, memory and process limits and no privileges. Ports are published only to `127.0.0.1`.
- Scan only repositories you own or are authorised to test. Dynamic tests hit only the sandboxed copy, never a live site.
- Agents cannot push or call GitHub. Only the publisher opens PRs, and always on a new branch. **A human always merges.**
- The only hard stop is the spending cap you set for each scan. A loop detector restarts agents that keep repeating themselves.

## Repository layout

<details>
<summary>Show</summary>
<br>

| Path | Contents |
| --- | --- |
| [`proofpr/harness/`](proofpr/harness/) | Agent loop, tools, guardrails, trace recorder, role prompts |
| [`proofpr/packs/`](proofpr/packs/) | Checker packs: security, api, ops, scale, jobs, database |
| [`proofpr/sandbox/`](proofpr/sandbox/) | Docker sandbox, generated Dockerfiles, services, load balancer, stub, load generator |
| [`proofpr/server/`](proofpr/server/) | FastAPI server, job queue, GitHub App |
| [`dashboard/`](dashboard/) | React dashboard |
| [`demo-app/`](demo-app/) | QuickNotes, the demo target with 5 planted bugs |
| [`bench/`](bench/) | Seeded-bug benchmark: 7 apps (one control), truth tests, runner, results |
| [`study/`](study/) | 100-repo study tooling: discovery, runner, baselines, metrics |
| [`docs/`](docs/) | Architecture, phase plans, status, report draft |
| [`tests/`](tests/) | Unit, wire (mock API), end-to-end (Docker) and CLI bridge tests |
</details>

## Tests

```bash
python -m pytest -m "not docker and not cli"   # fast: harness, packs, server, mock-API wire test
python -m pytest -m docker                     # end-to-end scans in Docker with a scripted model
python -m pytest -m cli                        # the Claude Code CLI bridge against the real CLI
```

## Status

ProofPR is a final-year engineering project in active development. The core pipeline, dashboard, server and benchmark work today. The 100-repo study and the hosted GitHub App come next. See [`docs/STATUS.md`](docs/STATUS.md) for what is done and verified, and what is still open.

## License

[MIT](LICENSE)
