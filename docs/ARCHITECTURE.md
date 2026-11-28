# ProofPR — Architecture

Last updated: 2026-11-28

## 1. Overview

ProofPR is our own AI agent harness that runs a vibe-coded app, proves its bugs, fixes them, proves the fixes, and opens a pull request with the evidence.

- **Who it is for:** founders, freelancers and small agencies who build apps with Lovable, Bolt, v0, Replit or Cursor and cannot judge code themselves.
- **What it checks:** security, APIs, database, scaling, background jobs and operations, not only security.
- **What makes it different:** a bug is reported only after a failing test proves it, and a fix ships only after that test passes and a regression run stays clean.
- **What the user gets:** pull requests with before/after evidence, plus a Production Readiness Score out of 100 for each category.
- **How it is built:** our own agent loop on the Claude API, with no agent framework. The sandbox, tools, checks and proof engine are our engineering.

## 2. How it works

A scan runs eight steps. A suspect leaves early if it cannot be proven, and a fix leaves early only when its retries are used up.

```mermaid
flowchart TD
    A["1. Connect<br/>repo link or GitHub app install"] --> B["2. Map<br/>read code: framework, routes, env, database"]
    B --> C["3. Boot<br/>start the app in a fresh Docker sandbox"]
    C -- "will not boot" --> S["Static-only checks<br/>boot failure becomes a finding"]
    C --> D["4. Hunt<br/>Explorer, Attacker, Code Reader agents"]
    D -- "suspects" --> E["5. Prove<br/>write a test that fails right now"]
    E -- "not reproducible" --> X["Dropped<br/>never reported"]
    E -- "proven" --> F["6. Fix<br/>Fixer agent makes the smallest patch"]
    F --> G["7. Verify<br/>separate agent reruns proof + regression"]
    G -- "fails: retry" --> F
    G -- "retries used up" --> U["Not fixed<br/>listed in the report"]
    G -- "passes" --> H["8. Publish<br/>PR with evidence and readiness score"]
```

## 3. System architecture

The harness core in the middle is what we build from scratch; Claude and GitHub are the only outside services.

```mermaid
flowchart TB
    Entry["Entry<br/>CLI now; GitHub App and dashboard in Phase 3"] --> Orch["Orchestrator<br/>runs the scan pipeline, picks packs,<br/>tracks findings and the spending cap"]
    Packs["Checker packs<br/>Security, API, DB, scale, jobs, ops"] --> Orch
    Orch --> Harness
    subgraph Harness["Harness core (ours)"]
        Loop["Agent loop"]
        Tools["Tool registry"]
        Guard["Guardrails"]
        Ctx["Context manager"]
        Trace["Trace recorder"]
        Roles["Six agent roles"]
    end
    Harness <-->|model calls| Claude["Claude API<br/>plans each step; never runs code"]
    Harness -->|tool calls| Sandbox
    subgraph Sandbox["Docker sandbox"]
        App["App under test"]
        PW["Playwright"]
        Proof["Proof tests"]
        Chaos["Load and chaos (Phase 2)"]
    end
    Harness --> Store[("Evidence store<br/>SQLite records, screenshots, logs, traces")]
    Orch --> Pub["Score + PR<br/>readiness score, PR on a new branch"]
    Pub --> GH["GitHub<br/>a human merges the PR"]
```

No agent touches the laptop or GitHub directly. Claude only plans, every tool call runs in the sandbox, and only the publisher opens PRs.

## 4. Agent harness design

ProofPR owns its agent loop: Python calls the Claude Messages API directly, runs every tool itself, and records every step.

### The loop

1. Send the role prompt, the task and the allowed tools to Claude (Opus 5.5, adaptive thinking, effort high; max in deep mode).
2. When Claude asks for a tool, the harness checks the guardrails, runs the tool and sends back the result.
3. Repeat until Claude finishes or the user's spending cap is reached.

### Tools

| Tool | What it does | Runs in | Allowed roles |
| --- | --- | --- | --- |
| `run_shell` | Runs any command | Scan container | Mapper, Fixer, Verifier |
| `read_file`, `search_code` | Reads and searches the repo | Scan container | All |
| `edit_file` | Replaces exact text in a file | Scan container | Fixer |
| `browser_open`, `click`, `fill`, `screenshot`, `console_errors` | Drives headless Chromium | Sandbox (Playwright) | Explorer, Attacker, Verifier |
| `http_request` | Calls the app's endpoints | Sandbox network | Attacker, Verifier |
| `write_proof_test`, `run_proof_test` | Saves and runs a reproduction test | Sandbox runner container | Attacker, Verifier |
| `load_test`, `slow_dependency`, `kill_db`, `restart_app`, `scale_replicas` | Load and chaos tests (Phase 2) | Sandbox | Stress packs |

### Agent roles

Each role starts with a fresh context holding only the app map and its own task.

| Role | Job |
| --- | --- |
| Mapper | Reads the repo and writes the app map: framework, pages, API routes, env vars, database |
| Explorer | Crawls every page and records crashes, console errors, failed requests and screenshots |
| Attacker | Runs each pack's checks against the running app and writes proof tests |
| Code Reader | Scans code statically to point the other agents at suspicious spots |
| Fixer | Writes the smallest patch that makes a proof test pass |
| Verifier | Separate from the Fixer; reruns the proof test and a regression crawl, then accepts or rejects |
| Reporter | Writes the PR text in plain English for non-coders |

### Context management

Tool outputs go to the model in full, using Claude's 1M-token context. Only very long logs are shortened, and the agent can read the full text from the evidence store whenever it needs it.

### Guardrails

- Every command runs inside the scan's container; the host machine is never touched.
- Inside the container, agents may run any command, because the container itself is the safety wall. The network reaches package registries and documentation sites only.
- No fixed step limit. The only stop is a spending cap the user sets per scan, and a loop detector restarts an agent that keeps repeating itself.
- No agent can push or call GitHub. Only the publisher opens PRs, always on a new branch, never on main.
- A human always merges.

### Trace recorder

Every model call and tool call is saved as a JSONL line with time, tokens and cost. The trace is the PR's evidence and the source of our metrics.

## 5. Checker packs

Every check is a pack with the same four steps, so adding a new category means adding a pack, not changing the core.

1. **Detect:** find suspects from code, config or a crawl.
2. **Prove:** write a test that fails on the current app. A suspect that cannot be proven is dropped, or listed as unverified.
3. **Fix:** the Fixer patches the code.
4. **Verify:** the Verifier reruns the proof test and a regression crawl.

**Implemented (2026-11-29):**

| Pack | Proven at runtime by the Tester | Configuration findings (deterministic) |
| --- | --- | --- |
| Security | `leaked_secret`, `idor`, `missing_auth`, `no_rate_limit`, `open_cors`, `sql_injection`, `plaintext_passwords` | `committed_env`, `secret_in_history`, `suspicious_package` (npm registry: package missing, or brand-new and barely used) |
| API | `crash_on_bad_input`, `double_submit`, `missing_validation`, `no_pagination`, `unverified_webhook`, `error_leak` | — |
| Operations | — | `no_health_check`, `no_logging`, `no_error_tracking`, `no_tests`, `no_ci`, `env_not_documented`, `boot_failure` |
| Scale | `stateful_server`, `breaks_under_load`, `missing_timeout`, `dependency_failure` | — |
| Jobs | `race_condition` | `in_process_scheduler` |
| Database | `database_outage`, `unbounded_query` | `supabase_rls_disabled`, `firebase_open_rules`, `missing_fk_index` (Prisma), `no_migrations` |

Deterministic leads (code patterns, the JavaScript the browser downloads, CORS probes) point the Tester at suspects for most runtime checks.

**Test directives** let a proof test recreate the conditions it needs, every time it runs:

| Directive | Effect |
| --- | --- |
| `# proofpr: replicas=2` | 2-4 copies of the app behind an nginx load balancer |
| `# proofpr: dependency_delay_ms=N` | every third-party call (URLs from env vars point at the stub) answers after N ms |
| `# proofpr: dependency_status=503` | the third party fails |
| `# proofpr: database_down=true` | the app's database is stopped after the app starts |
| `# proofpr: restart_between=true` | `setup` tests run, the app restarts, the rest run; `/shared` carries state between phases |

**Still to do:** dev/prod config split, N+1 query counting, query plans, connection pooling, local Supabase and Firebase emulators, cost and privacy pack.

**Production Readiness Score.** Each pack scores 0 to 100 from its proven findings, weighted by severity. The overall score is a weighted average of the packs; the weights are set in Phase 1.

## 6. Data model and evidence

Six records describe a scan. Records live in SQLite and evidence files sit in one folder per scan.

| Record | Key fields | Rule |
| --- | --- | --- |
| Scan | id, repo URL, commit SHA, status, start and end time, cost, overall score | One per run |
| Finding | id, scan id, pack, check, severity, location, status | Status moves forward only: suspected, proven, fixed or unfixed; or dropped |
| Proof | finding id, test file, failing output, screenshots, logs | Must fail before any fix is tried |
| Fix | finding id, diff, attempt count, Verifier verdict | Default 3 attempts, adjustable per scan |
| Score | scan id, score per pack, overall score | Counts proven findings only |
| Trace | scan id, role, step, tool, tokens, cost, duration | One JSONL line per step |

In Phase 3 the store can move to Postgres plus object storage for the hosted product.

## 7. Tech stack and repo structure

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.12 | Strong SDKs for Docker, Playwright and the Claude API |
| Model | Claude Opus 5.5 via the Anthropic Python SDK (Messages API) | Our own loop, no agent framework |
| Sandbox | Docker 29.4 with the Docker SDK for Python | Isolates untrusted code per scan |
| Browser | Playwright with headless Chromium | Crawling, clicking, screenshots |
| Load and chaos (Phase 2) | k6 or autocannon, nginx, Toxiproxy | Load tests, load balancer test, slow dependencies |
| Storage | SQLite plus evidence folders | Zero setup |
| CLI | Typer: `proofpr scan <repo-url>` | Fast to build, easy to demo |
| GitHub | gh CLI now, GitHub App in Phase 3 | Opens branches and PRs |
| Dashboard (Phase 3) | FastAPI backend, React frontend | Scan history and scores |

```text
proofpr/
  cli.py              # proofpr scan <repo-url>
  orchestrator.py     # scan pipeline and finding states
  harness/
    loop.py           # agent loop on the Messages API
    tools/            # shell, files, browser, http, proof tests
    roles/            # one prompt per role
    guardrails.py     # spending cap, loop detector
    context.py        # long-output handling
    trace.py          # JSONL recorder
  sandbox/
    docker.py         # build, boot, health check, teardown
  packs/
    base.py           # Detect / Prove / Fix / Verify interface
    security/  api/  ops/  database/  scale/  jobs/
  scoring.py
  store.py            # SQLite and evidence folders
  publisher.py        # branch, commit, PR via gh
demo-app/             # vibe-coded app with planted bugs
docs/
tests/
```

## 8. Safety and ethics

ProofPR runs code it has never seen, so every scan is treated as potentially hostile.

- **Isolation:** each scan gets a fresh container with CPU and memory limits, no privileged mode and no host folders except a scratch folder. The container is deleted when the scan ends.
- **Permission:** we scan only repos the user owns or is authorised to scan. In Phase 3 the GitHub App install is that permission.
- **No live attacks:** dynamic tests hit only the copy running inside our sandbox, never a deployed site. Attacking systems without permission is illegal under India's IT Act 2000.
- **Secrets:** our own keys come from environment variables. The app under test gets fake keys, and real secrets found in code are masked in PRs and logs.
- **Research study:** we publish aggregate numbers only, never name vulnerable repos, and tell repo owners privately.
- **Human in charge:** agents cannot push or merge; a person reviews and merges every PR.

## 9. Build plan

The plan delivers a working demo tonight and a finished, launched project by March 2027. Each phase has its own file with tasks, deliverables and the gate to pass.

| Phase | When | Scope | Gate to pass | Detail |
| --- | --- | --- | --- | --- |
| 0. MVP | Tonight, 6 to 7 h | Harness loop, Docker sandbox, demo app, 5 checks, fix and verify, PR with proof | 3 of 5 planted bugs fixed, each with proof | [phase-0-mvp.md](phases/phase-0-mvp.md) |
| 1. Core | December 2026 | Pack interface; Security, API and Ops packs; score v1; seeded-bug benchmark | Benchmark runs end to end | [phase-1-core.md](phases/phase-1-core.md) |
| 2. Stress | January 2027 | Load, load balancer, race, timeout and cron tests; Database pack; Supabase and Firebase | All 6 categories get a score | [phase-2-stress.md](phases/phase-2-stress.md) |
| 3. Product | January to February 2027 | GitHub App and web dashboard; scan on every push | An outside user scans their repo unaided | [phase-3-product.md](phases/phase-3-product.md) |
| 4. Study | February 2027 | 100 public vibe-coded repos in the sandbox; recall, precision, fix rate, cost | Results table complete | [phase-4-study.md](phases/phase-4-study.md) |
| 5. Launch | March 2027 | Report and paper, presentation, open-source core, public launch | Project submitted and launched | [phase-5-launch.md](phases/phase-5-launch.md) |

```mermaid
gantt
    title ProofPR build plan
    dateFormat YYYY-MM-DD
    section Build
    Phase 0 MVP        :p0, 2026-11-28, 1d
    Phase 1 Core       :p1, 2026-12-01, 31d
    Phase 2 Stress     :p2, 2027-01-01, 31d
    Phase 3 Product    :p3, 2027-01-15, 45d
    section Results
    Phase 4 Study      :p4, 2027-02-01, 28d
    Phase 5 Launch     :p5, 2027-03-01, 31d
```

## 10. Evaluation and metrics

The results chapter answers one question: how many real bugs does ProofPR find, prove and fix, and at what cost per scan?

- **Seeded benchmark:** apps with bugs we plant ourselves, so the right answer is known. This measures recall.
- **Wild study:** 100 public vibe-coded repos, each run only inside our sandbox, with every finding checked by hand. This measures precision.

| Metric | Definition | Dataset |
| --- | --- | --- |
| Recall | Planted bugs found / planted bugs | Seeded |
| Precision | Proven findings confirmed by hand / proven findings | Wild |
| Proof rate | Suspects proven / suspects | Both |
| Fix rate | Fixes accepted by the Verifier / proven findings | Both |
| Regression rate | Fixes that break another flow / accepted fixes | Both |
| Boot rate | Repos that start in the sandbox / repos | Wild |
| Cost per scan | API spend in USD | Both |
| Time per scan | Minutes from start to PR | Both |

**Baselines.** We compare ProofPR with a static scanner run alone (Semgrep plus Gitleaks) and with an LLM reviewer that has no runtime proof. An ablation, the same run without the Verifier, shows what independent verification adds.

## 11. Risks and mitigations

| Risk | What breaks | Mitigation |
| --- | --- | --- |
| App will not boot (missing env vars, external services) | No dynamic checks | Mapper writes fake env values; local Postgres in the sandbox; fall back to static checks and report the boot failure as a finding |
| Bad or unsafe fixes | Broken PRs | Independent Verifier plus regression crawl; retries adjustable per scan; a human merges |
| API cost per scan grows | Study becomes unaffordable | Per-scan spending cap, prompt caching; a cheaper model for worker roles if we choose to |
| Malicious repo escapes the sandbox | Laptop compromised | No privileged containers, resource limits, no host folders, network limited |
| Scope creep | Nothing finishes | One stack (Node and React) until Phase 2; the pack interface keeps new checks separate |
| A big player adds runtime proof | Weaker pitch | Stay focused on vibe-coded apps and production-readiness packs; open-source core |
| Docker or Playwright trouble on Windows | Lost hours | Test the sandbox first; keep a 1-hour buffer |

## 12. Go-to-market

We lead with a free scan that shows proof, and charge for the fix PRs.

- **Customer:** non-technical founders about to launch, plus Indian freelancers and agencies shipping client apps fast.
- **Model:** the free scan shows the top 3 proven problems; the paid tier opens the fix PRs and re-scans on every push.

Launch steps:

1. Open-source the core on GitHub; stars are free marketing.
2. Publish the 100-repo study (aggregate numbers only) on r/vibecoding, r/lovable, X, Hacker News and Indie Hackers.
3. List the GitHub App on the Marketplace and launch on Product Hunt.
4. Partner with vibe-coding courses and communities.

| Category | Examples | What they miss |
| --- | --- | --- |
| PR review bots | CodeRabbit, Cursor BugBot, Copilot code review | Read code and comment; never run the app |
| Coding agents | Copilot coding agent, Devin, [GitHub Agentic Autofix](https://qatechtools.com/2026/10/16/github-agentic-autofix-code-scanning-qa/), [Google Stitch Loop](https://www.testingcatalog.com/early-look-at-loop-new-autonomous-ai-agent-from-google/) | Fix what they are assigned; verify with unit tests that vibe-coded apps rarely have |
| Vibe-app security scanners | [CheckVibe](https://checkvibe.dev/), [VibeSafe](https://www.vibesafe.info/), [vibecheck](https://www.vibecheck.it.com/), [VibeZero](https://vibezero.io/) | Security only; some open autofix PRs, but runtime proof is not confirmed |
| Runtime scanner | [Vibe Iterator](https://pypi.org/project/vibe-iterator/) | Proves bugs in a real browser but does not fix them |

The competitor notes come from a web search on 2026-11-28 and need a closer look at each product before any public claim.

## 13. Open questions

- [ ] Claude API key, and the monthly budget for the 100-repo study
- [ ] Team size, and who owns each phase
- [ ] The guide's requirements: is a research paper needed, and are there approved technologies?
- [ ] Final product name (ProofPR is a working name)
- [ ] Score weights for each pack
- [ ] Price of the paid tier
- [ ] First platform after plain Node and React: Lovable with Supabase, or Firebase?
