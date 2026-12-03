# Status — 2026-12-03

Built overnight; every step is a commit in this repo's history (`git log --oneline`). This page says what is **done and verified**, what is **ready but waiting on you**, and what is **not built yet**.

## Verified without an API key

| What | How it was verified |
| --- | --- |
| Full pipeline: clone → map → Docker boot → browser crawl → prove → fix → verify → commit → report | End-to-end test with a scripted model, real Docker and git (`pytest -m docker`): bugs proven, fixed, one rejected attempt rolled back and retried |
| Offline demo of the whole flow | `python -m proofpr demo`: 3 bugs proven and fixed on the demo app, score 80 → 95 |
| Our harness talks to the Claude API correctly | Wire test against a mock streaming Messages API: request shape (fallbacks, effort, adaptive thinking, caching, eager tool streaming), multi-turn replay of thinking and tool blocks, cost accounting |
| Sandbox: generated Dockerfiles (Express, Next.js, Vite), Postgres, replicas behind nginx, slow/failing third parties, database outages | All 7 benchmark apps boot; every directive-based truth test behaves as expected |
| Benchmark is sound | See the table below: every planted bug confirmed present by an independent truth test |
| Static baseline | Semgrep + Gitleaks flag only a few planted bugs (table below) |
| Dashboard | Built and screenshotted: scans, proof before/after, pack scores, readiness trend, per-repo settings, configuration, leads, agent timeline, screenshots, PR text, deletion |
| Server, queue, GitHub App code | API tests: webhook signatures, install/push events, path traversal blocked, token auth, worker, JWT |
| Unit and wire tests | 40 passing (`pytest -m "not docker and not cli"`); 3 Docker end-to-end tests passing (`pytest -m docker`) |

### Benchmark numbers (details: `bench/results/SUMMARY.md`)

| Measure | Result |
| --- | --- |
| Apps that boot in the sandbox | 7/7 (Express, Next.js, Vite, Postgres) |
| Planted bugs confirmed present by independent truth tests | 22/22 |
| Planted bugs with a deterministic lead (before any model runs) | 22/22 |
| Expected configuration findings detected | 17/17 |
| Planted bugs flagged by Semgrep + Gitleaks | 2/22 |

## Real runs without an API key: the Claude Code CLI bridge

Agents now run through `claude -p` (`--via cli`, automatic when no key is set). The CLI runs with no built-in tools, in safe mode, with no MCP servers and in an empty folder. Verified by `pytest -m cli`: a real agent called a tool, got the result back on the same session and finished.

**Phase 0 gate passed (2026-11-29).** First real scan of `AnshulSharma9340/proofpr-demo-app` (all testing GitHub activity uses that account):

| Measure | Result |
| --- | --- |
| Proven problems | 10: all 5 planted bugs, plus plain-text passwords, negative quantities, stack traces in error pages, state lost behind a load balancer, no paging |
| Fixed and verified | 9 of 10, all 5 planted bugs among them. 8 came in the first run; F10 (paging) came on `proofpr resume --retry-unfixed`, after the Verifier made the Fixer also keep older notes reachable in the UI. |
| Not fixed | F9: sessions kept in one server's memory. Three attempts were rejected on the merits, so ProofPR reported it instead of shipping a weak fix. |
| Production Readiness Score | 58 → 91 |
| Run | 34 min first pass, plus 12 min resume (Claude Code CLI bridge) |
| Pull request | https://github.com/AnshulSharma9340/proofpr-demo-app/pull/1: one PR, updated by the resume; 9 commits, one per fix, proof tests included |

Benchmark scans: 4 of 7 apps done before the run was stopped by low system memory: recall 18/18, really fixed 18/18 by independent truth tests, $83.55 (`bench/results/20261129-035713-scan-partial.md`). nextnotes, vitestore and cleanapp are left; nextnotes can resume from its checkpoint. The LLM-only baseline is done (`study/baselines/SUMMARY.md`).

## Ready, waiting on you

| Step | Why it waits | What to do |
| --- | --- | --- |
| 100-repo study | Real money, your budget, your guide's view on licences | Review `study/repos.draft.csv` (50 permissive app repos found), save as `study/repos.csv`, then `python -m study.run_study --total-budget <USD>` |
| GitHub App | Needs your GitHub account | `docs/github-app.md` |
| Launch: posts, Product Hunt (the repo is already open source) | Public and outward-facing | Your call; plan in `docs/phases/phase-5-launch.md` |
| Privacy policy | Needs your contact details and a review | `docs/privacy-policy-draft.md` |

## Not built yet (honest list)

- Dev/prod config check; severity overrides per pack.
- N+1 query counting, query-plan index checks, connection pooling.
- Local Supabase and Firebase emulators (static rule checks are done).
- Diff-aware rescans, sign in with GitHub, auto-merge (left out on purpose: a human merges).
- 3 more benchmark apps to reach the planned 10 (7 exist, including the control app).
- Real slides and the backup demo video (outline and script are written).

## Where things are

- Code: public repo https://github.com/AnshulSharma9340/proofpr (MIT licence); demo target https://github.com/AnshulSharma9340/proofpr-demo-app (public)
- How it works: `docs/ARCHITECTURE.md` · phases: `docs/phases/` · report draft: `docs/report/report-draft.md`
- Presentation outline: `docs/presentation.md` · demo script: `docs/demo-script.md`
- Benchmark results: `bench/results/` · static baseline: `study/baselines/`
