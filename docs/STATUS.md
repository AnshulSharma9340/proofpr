# Status — 2026-11-29

Built overnight, everything committed in this repo's git history. What is **done and verified**, what is **ready but waiting on you**, and what is **not built yet**.

## Verified without an API key

| What | How it was verified |
| --- | --- |
| Full pipeline: clone → map → Docker boot → browser crawl → prove → fix → verify → commit → report | End-to-end test with a scripted model, real Docker and git (`pytest -m docker`): 2 bugs proven, 2 fixed, one rejected attempt rolled back and retried |
| Offline demo of the whole flow | `python -m proofpr demo`: 3 bugs proven and fixed on the demo app, score 80 → 95 |
| Our harness talks to the Claude API correctly | Wire test against a mock streaming Messages API: request shape (fallbacks, effort, adaptive thinking, caching, eager tool streaming), multi-turn replay of thinking and tool blocks, cost accounting |
| Sandbox: generated Dockerfiles, Postgres, Vite build, replicas behind nginx, slow and failing third parties | All 6 benchmark apps boot; every directive-based truth test behaves as expected |
| Benchmark is sound | 18/18 planted bugs confirmed present by independent truth tests; 13/13 expected configuration findings detected |
| Deterministic leads | Point at 18/18 planted bugs before any model runs (16 from code, 2 from the browser and HTTP probes) |
| Static baseline | Semgrep + Gitleaks flag 2/18 planted bugs |
| Dashboard | Built and screenshotted (light and dark): scans, proof before/after, pack scores, configuration, leads, agent timeline, screenshots, PR text, deletion |
| Server, queue, GitHub App code | 8 API tests: webhook signatures, install/push events, path traversal blocked, token auth, worker, JWT |
| Unit tests | 28 passing (`pytest -m "not docker"`) |

## Ready, waiting on you

| Step | Why it waits | What to do |
| --- | --- | --- |
| **The first real scan (Phase 0 gate)** | Needs a Claude API key | `setx ANTHROPIC_API_KEY "<key>"`, open a new terminal, `.venv/Scripts/python -m proofpr doctor`, then `.venv/Scripts/python -m proofpr scan https://github.com/anshulsharma9111/proofpr-demo-app --max-cost 10` |
| Benchmark scans (recall, oracle fix rate, cost) | API key + a few dollars | `.venv/Scripts/python -m bench.run scan --max-cost 5`, then again with `--no-verifier` for the ablation |
| LLM-only baseline | API key | `.venv/Scripts/python -m study.baselines llm --apps --max-cost 2` |
| 100-repo study | Real money; your budget decision; your guide's view on licences | Review `study/repos.draft.csv` (50 permissive app repos found) → save as `study/repos.csv` → `python -m study.run_study --total-budget <USD>` |
| GitHub App | Needs your GitHub account | Steps in `docs/github-app.md` |
| Launch (open-source, posts, Product Hunt) | Public and outward-facing | Your call; plan in `docs/phases/phase-5-launch.md` |
| Licence for the repo | Your decision | MIT or Apache-2.0 are the usual choices |
| Push this repo to GitHub | Not asked yet | `gh repo create proofpr --private --source . --push` |

## Not built yet (honest list)

- Resume a crashed scan from its last step (the study runner already resumes per repo).
- Dev/prod config check; severity overrides per pack.
- Restart-based and kill-the-database chaos proofs; query counting for N+1; query-plan index checks; connection pooling.
- Local Supabase and Firebase emulators (static rule checks are done).
- Diff-aware rescans; sign in with GitHub; score trend chart; settings screen; auto-merge; privacy policy text.
- 4 more benchmark apps to reach the planned 10 (6 exist).

## Where things are

- How it works: `docs/ARCHITECTURE.md` · phases: `docs/phases/` · report draft: `docs/report/report-draft.md`
- Presentation outline: `docs/presentation.md` · demo script: `docs/demo-script.md`
- Benchmark results: `bench/results/` · static baseline: `study/baselines/`
