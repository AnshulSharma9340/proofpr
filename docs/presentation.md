# Presentation outline (12 slides, ~12 minutes)

| # | Slide | What to say | Visual |
| --- | --- | --- | --- |
| 1 | ProofPR: every PR comes with proof | One line: an agent harness that proves bugs in vibe-coded apps, fixes them and proves the fixes | Logo + dashboard hero (score 80 → 95) |
| 2 | Anyone can ship an app now | AI builders let non-programmers ship in hours; they can't judge the code | Screenshot of an AI builder prompt → app |
| 3 | What goes wrong | Leaked keys, IDOR, no rate limits, open databases, breaks on 2 servers | The 6 packs as icons |
| 4 | Why existing tools don't solve it | Static tools read code; agents fix assigned issues; scanners only do security | The competitor table from the report |
| 5 | Our idea: proof before report, proof after fix | A finding exists only if a test fails on the running app; a fix ships only if it passes | Pipeline diagram (8 steps, 2 early exits) |
| 6 | The harness we built | Own loop on the Claude API, tools, guardrails, trace; 4 agents with fresh contexts | Architecture diagram |
| 7 | The sandbox | Docker isolation, databases, a stub third party, replicas behind nginx, test directives | Sandbox diagram |
| 8 | **Live demo** | See demo-script.md | Terminal + dashboard |
| 9 | How we measure | Seeded benchmark with independent truth tests; 100-repo study; baselines | Methodology table |
| 10 | Results | Benchmark recall and oracle fix rate; static tools 2/18 vs ProofPR | Bar chart: ProofPR vs Semgrep+Gitleaks |
| 11 | Going to market | Free proof scan, paid fix PRs; open-source core; GitHub App | GTM steps |
| 12 | Limitations and next steps | Honest list; what Phase 2+ adds | — |

## Questions to prepare for

- **How is this different from Copilot, CodeRabbit or Devin?** They read code or fix what they are told; ProofPR runs the app, proves the bug, and proves the fix with tests that you can rerun.
- **Isn't this just a ChatGPT wrapper?** The model only plans. The sandbox, the tools, the proof engine, the verification loop, the packs and the benchmark are our engineering, and we measure them.
- **What if the AI writes a fake fix?** The proof must pass twice on a fresh build; smoke tests and earlier fixes must still pass; a separate Verifier reviews the diff; and on the benchmark, our own truth tests check it.
- **Is running strangers' code safe?** Docker isolation with limits and no privileges; only authorised repos; never live sites.
- **What does a scan cost?** **[TODO: from benchmark runs.]**
