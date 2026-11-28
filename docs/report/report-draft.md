# ProofPR: Proof-Carrying Repair of Vibe-Coded Web Applications with an Agent Harness

*Major project report: working draft. Sections marked **[TODO]** need numbers from runs that require an API key and budget, or a decision from the guide.*

---

## Abstract

AI app builders let people with no programming background ship web applications in hours. These "vibe-coded" apps often reach users with leaked keys, missing access checks, and code that breaks under real traffic. Existing tools either read code without running it, producing warnings their users cannot judge, or fix only the issues they are assigned and verify with unit tests these apps rarely have.

ProofPR is an agent harness that runs the app in an isolated Docker sandbox and has AI agents explore it. It reports a problem only after a test proves it on the running app, and opens a pull request only after the fix passes that test, the app's normal behaviour and an independent review. Its checks cover security, API robustness, scaling (load balancers, load, slow third parties), background jobs, databases (including Supabase and Firebase rules) and operations.

On a seeded benchmark of 7 apps with 22 planted bugs, all of which boot in the sandbox, deterministic checks point at 22/22 planted bugs before any model runs. Semgrep and Gitleaks combined flag 2/22. An LLM code reviewer using the same model mentions all 22, but only among 66 unproven claims, 7 of them on a control app with no planted bugs. **[TODO: recall, oracle-verified fix rate and cost of full scans, and the precision measured on 100 public vibe-coded repositories.]**

---

## 1. Introduction

### 1.1 Problem

Tools like Lovable, Bolt, v0, Replit and Cursor generate complete applications from a description. Their users can usually describe what the app should do, but cannot read the code to judge whether it is safe. The gaps follow a pattern:

- secrets shipped to the browser;
- endpoints that check *who you are* but not *what you may access*;
- databases open to the internet;
- no rate limits, timeouts, idempotency or input validation;
- state kept in one server's memory, so the app breaks once it runs on two.

### 1.2 Why current tools fall short for this audience

- **Code reviewers and static scanners** (CodeRabbit, Semgrep, Gitleaks) read code. They miss problems that only appear at runtime, and report warnings a non-programmer cannot triage.
- **Coding agents** (Copilot coding agent, Devin, GitHub Agentic Autofix) fix the issue they are given. They verify with unit tests that vibe-coded apps rarely have.
- **Vibe-app scanners** (CheckVibe, VibeSafe, vibecheck, VibeZero) focus on security. We could not confirm from public material that any of them proves a problem at runtime before reporting it.

### 1.3 Objectives

1. Build our own agent harness (loop, tools, guardrails, tracing) on the Claude Messages API, without an agent framework.
2. Run untrusted apps safely and reproducibly, including the conditions that expose scaling bugs: replicas behind a load balancer, slow or failing third parties, concurrent requests.
3. Report only proven problems, and ship only verified fixes.
4. Measure recall, precision, fix rate and cost on a seeded benchmark with independent ground truth, and on 100 public vibe-coded repositories.

### 1.4 Contributions

- **Proof-before-report and proof-after-fix:** every finding is backed by a test that fails twice on a fresh copy of the app; every fix must make it pass twice, keep the smoke tests and earlier fixes passing, and survive a browser crawl and an independent Verifier agent.
- **Test directives:** a proof test declares the conditions it needs (`replicas=2`, `dependency_delay_ms`, `dependency_status`), so scaling bugs are as reproducible as logic bugs.
- **A production-readiness model** beyond security: 6 packs and a score per pack.
- **A seeded benchmark with independent truth tests:** a fix counts only when *our* test, not ProofPR's own, passes afterwards.

---

## 2. Related work

| Category | Examples | Relation to ProofPR |
| --- | --- | --- |
| Static analysis | Semgrep, Gitleaks, CodeQL | Fast and cheap, but no runtime evidence; used as our baseline |
| AI PR review | CodeRabbit, Cursor BugBot, Copilot code review | Comment on diffs; never run the app |
| Coding agents | SWE-agent, OpenHands, Copilot coding agent, Devin, GitHub Agentic Autofix | Fix assigned issues; verification via unit tests or CodeQL |
| Dynamic testing (DAST) | OWASP ZAP, Burp Suite | Probe running apps, but do not fix code and need expert setup |
| Vibe-app scanners | CheckVibe, VibeSafe, vibecheck, VibeZero, Vibe Iterator | Closest market; security-focused; runtime proof plus fixes not confirmed |

**[TODO: verify and cite each product page and paper before submission; the competitor notes come from a web search on 2026-11-28.]**

---

## 3. System design

The full design, with diagrams, is in [ARCHITECTURE.md](../ARCHITECTURE.md). In summary:

- **Pipeline:** Connect → Map → Boot → Hunt → Prove → Fix → Verify → Publish.
- **Harness:** our own loop on the Messages API. Tools are validated against their schemas before running (inputs stream eagerly). A loop detector warns and then stops agents that repeat a call. The only hard limit is the user's spending cap. Every model call and tool call is traced with tokens and cost.
- **Agents:** Mapper, Tester, Fixer and Verifier, each with a fresh context and only the tools its role needs. The Verifier never sees the Fixer's reasoning, only the finding, the proof, the diff and the harness's results.
- **Sandbox:** the app, its databases and a third-party stub run on a per-scan Docker network, with resource limits and no privileges. Proof tests run in a separate runner container. An nginx load balancer fronts N replicas when a test asks for it.
- **Packs:** each check has guidance for the Tester, optional deterministic leads, and, for configuration problems, deterministic evidence alone.

---

## 4. Implementation

| Part | Technology | Notes |
| --- | --- | --- |
| Harness, pipeline, packs, sandbox, server | Python 3.12, Anthropic SDK (Messages API, streaming, adaptive thinking, server-side refusal fallback, prompt caching) | 4,188 lines in 37 files, plus 86 lines of role prompts; no agent framework |
| Sandbox | Docker SDK | Generated Dockerfiles for Express, Next.js, Vite, FastAPI, Flask, Django; Postgres, MySQL, MongoDB, Redis |
| Browser | Playwright (headless Chromium) | Crawl, screenshots, console and network errors, served JavaScript |
| Server | FastAPI, SQLite job queue | GitHub App webhooks with HMAC verification, JWT and installation tokens |
| Dashboard | React, Vite | 926 lines: proof viewer, pack scores, readiness trend, per-repo settings, agent timeline |
| Benchmark and study tooling | Python | 1,055 lines; 7 benchmark apps (681 lines of app code) |
| Tests | pytest | 677 lines: 30 unit and wire tests (mock Messages API, multi-turn), plus an end-to-end scan in Docker with a scripted model |

Dashboard screenshots from the real demo scan:

| Screenshot | What it shows |
| --- | --- |
| ![Scan overview](img/scan-overview.png) | Readiness score 58 → 91, pack scores, a finding with the fixer's plain-English summary |
| ![Proof](img/scan-proof.png) | The proof: the test's failing output before the fix and passing output after |
| ![Agent timeline](img/agent-timeline.png) | Every agent with its cost, and every model call and tool call in order |
| ![Configuration](img/configuration.png) | Configuration findings proven from the repository itself |

---

## 5. Evaluation methodology

### 5.1 Seeded benchmark

Six small apps written in the style of AI-generated code:

| App | Stack | Planted bugs |
| --- | --- | --- |
| quicknotes | Express | 5 |
| shopfast | Express, no Dockerfile | 6 |
| scaleboard | Express, express-session | 3 |
| pgtasks | Express, Postgres | 4 |
| nextnotes | Next.js 14 app router, no Dockerfile | 3 |
| vitestore | React, Vite, Supabase client | 1 |
| cleanapp | Express, carefully written | 0 (control) |

Together they cover security, API, scaling, concurrency and database bugs. For every planted bug we wrote a **truth test** independently of ProofPR. It fails on the app as shipped (`bench.run validate` confirms this) and passes only when the bug is really fixed.

### 5.2 Metrics

| Metric | Definition | Dataset |
| --- | --- | --- |
| Recall | Planted bugs found / planted bugs | Benchmark |
| Oracle fix rate | Truth tests passing after ProofPR's fixes / bugs found | Benchmark |
| Precision | Findings confirmed real by two reviewers / findings labelled | Study |
| Reviewer agreement | Cohen's kappa between the two reviewers | Study |
| Boot rate | Repos that start in the sandbox / repos | Study |
| Cost and time per scan | USD and minutes | Both |

### 5.3 Baselines and ablation

- **Static baseline:** Semgrep (`p/javascript`, `p/secrets`) and Gitleaks.
- **LLM-only baseline:** the same model with read-only file tools and no way to run the app.
- **Ablation:** ProofPR without the Verifier.

### 5.4 Study of public repositories

Candidates come from a GitHub search for markers that AI builders leave in READMEs. We filter to small application repositories with permissive licences, then review the list by hand.

The study runs in **report-only mode**: no pull requests on other people's repositories, and no requests to any live site. We publish aggregate numbers only, and owners are told privately.

---

## 6. Results

### 6.1 The benchmark is sound, and deterministic leads already cover most bugs

| App | Boots | Planted bugs present | With a deterministic lead | Expected config findings |
| --- | --- | --- | --- | --- |
| quicknotes | yes | 5/5 | 5/5 | 4/4 |
| shopfast | yes | 6/6 | 6/6 | 3/3 |
| scaleboard | yes | 3/3 | 3/3 | 3/3 |
| pgtasks | yes | 4/4 | 4/4 | 2/2 |
| nextnotes | yes | 3/3 | 3/3 | 3/3 |
| vitestore | yes | 1/1 | 1/1 | 2/2 |
| cleanapp (control) | yes | — | — | — |
| **Total** | **7/7** | **22/22** | **22/22** | **17/17** |

Every planted bug is confirmed present by its truth test. Every app boots, including those with generated Dockerfiles (Express, Next.js, Vite) and the one needing Postgres. On the control app the deterministic checks raise 3 leads (suspicions, one of them a real scaling issue) and 2 low-severity configuration findings.

### 6.2 Baselines: static tools miss runtime bugs; an LLM reader finds them but proves nothing

| Baseline | Planted bugs flagged | Findings reported | Proven | Cost |
| --- | --- | --- | --- | --- |
| Semgrep + Gitleaks | 2/22 | 11 | 0 | free |
| LLM code reviewer, no runtime (same model as ProofPR, via the Claude Code CLI) | 22/22 | 66, including 7 on the control app | 0 | ~$0.1 per app at list prices |

The two baselines fail in opposite ways.

**Static tools flag only 2/22:** shopfast's open CORS, and the service-role JWT in vitestore's committed `.env`. Their other output is 8 Semgrep rules on scaleboard: 6 cookie settings, a hardcoded session secret (real, though not planted) and a path-join warning.

**The LLM reviewer mentions every planted bug, but as one of 66 unranked claims.** Its 7 claims on the control app are plausible code-review remarks: memory growth, sessions that never expire, user enumeration by timing, a missing `trust proxy`. None was planted, none is proven, and nothing tells the founder which of the 66 matter.

ProofPR's contribution is therefore not recall over an LLM reader. It is **evidence**:
- a finding exists only when a test fails on the running app;
- a fix ships only when that test passes, normal behaviour still works, and an independent reviewer agrees;
- on the benchmark, our own truth tests check the fix again.

**[TODO: precision of the LLM reviewer's 44 unmatched claims, labelled by hand.]**

They missed:
- every IDOR
- the SQL injection in a template literal
- the race condition
- crashes on bad input and on a database outage
- double-submit, missing rate limits and the forged webhook
- every scaling bug
- the OpenAI-style key in nextnotes' committed `.env`

### 6.3 Full scans

**The demo app, first real run** (Claude Opus 5.5 through the Claude Code CLI bridge, effort high):

| Measure | Result |
| --- | --- |
| Proven problems | 10: the 5 planted bugs plus 5 genuine extra issues (plain-text passwords, negative quantities, stack traces in error pages, sessions lost behind a load balancer, no paging) |
| Fixed and verified | 8, including all 5 planted bugs |
| Production Readiness Score | 58 → 88 |
| Time and model calls | 34 minutes and 120 calls for the first pass, plus a 12-minute resume |
| Cost | $20.65 at API list prices for both runs (it ran on a Claude subscription via the CLI) |

Notable behaviour:

- The Tester used the `replicas=2` directive on its own to prove a scaling bug.
- The Verifier rejected one paging fix on its merits, and the Fixer's next attempt answered its feedback.
- Several verification turns were declined by the model's safety classifier: security-flavoured proof tests can look like attacks. Two findings ran out of attempts that way. The bridge now retries declined turns on fallback models.

**[TODO: `python -m bench.run scan` → recall, oracle fix rate, unmatched findings, cost and time per app.]**

### 6.4 Study of 100 public repositories

**[TODO: `python -m study.run_study`, labelling, then `python -m study.metrics`.]**

---

## 7. Limitations and threats to validity

- **Benchmark authorship:** the authors wrote the benchmark apps, so they may reflect our assumptions. The public-repo study counters this.
- **Boot rate:** apps that need external services we cannot fake won't start. Those fall back to static checks and are reported honestly.
- **Model variance:** agent runs are not deterministic. Report the mean and spread over repeated benchmark runs **[TODO: 3 runs]**.
- **Proof tests define the bug:** a weak proof test could accept a weak fix. The independent Verifier and the truth tests mitigate this, and measure it.
- **Scope:** JavaScript and TypeScript web apps first. Python apps boot, but have fewer checks.

---

## 8. Future work

- Restart-based and kill-the-database chaos proofs (in-process schedulers, missing transactions).
- Dynamic Supabase and Firebase checks against local emulators.
- Proofs through the browser UI (e.g. a double click recorded with Playwright), not only HTTP.
- An auto-merge option for low-risk fixes, off by default.

---

## 9. Conclusion

**[TODO: after results.]** Proof before report, and proof after fix, turn an AI's opinion about code into evidence a non-programmer can act on.
