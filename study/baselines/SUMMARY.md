# Baselines vs the seeded benchmark

## Semgrep + Gitleaks: 2/22 planted bugs flagged, 11 findings reported (none proven)

| App | Planted bugs flagged | Findings reported |
| --- | --- | --- |
| quicknotes | 0/5 | 0 |
| shopfast | 1/6 | 1 |
| scaleboard | 0/3 | 9 |
| pgtasks | 0/4 | 0 |
| nextnotes | 0/3 | 0 |
| vitestore | 1/1 | 1 |
| cleanapp | 0/0 | 0 |

## LLM reviewer, no runtime (same model as ProofPR): 22/22 planted bugs flagged, 66 findings reported (none proven)

| App | Planted bugs flagged | Findings reported |
| --- | --- | --- |
| quicknotes | 5/5 | 11 |
| shopfast | 6/6 | 9 |
| scaleboard | 3/3 | 12 |
| pgtasks | 4/4 | 11 |
| nextnotes | 3/3 | 10 |
| vitestore | 1/1 | 6 |
| cleanapp | 0/0 | 7 |
