# Benchmark summary — 2026-11-29

Seven apps (six with planted bugs, one carefully written control app), 22 planted bugs. Every bug has an independent truth test written by us, not by ProofPR's agents.

## The benchmark is sound (no API key needed)

`python -m bench.run validate`:

| App | Stack | Boots in the sandbox | Planted bugs present | Bugs with a deterministic lead | Expected configuration findings found |
| --- | --- | --- | --- | --- | --- |
| quicknotes | Express | yes | 5/5 | 5/5 | 4/4 |
| shopfast | Express, no Dockerfile (generated) | yes | 6/6 | 6/6 | 3/3 |
| scaleboard | Express + express-session | yes | 3/3 | 3/3 | 3/3 |
| pgtasks | Express + Postgres | yes | 4/4 | 4/4 | 2/2 |
| nextnotes | Next.js 14 app router (generated Dockerfile) | yes | 3/3 | 3/3 | 3/3 |
| vitestore | React + Vite + Supabase client | yes | 1/1 | 1/1 | 2/2 |
| cleanapp | Express, carefully written (control) | yes | — | — | — |
| **Total** | | **7/7** | **22/22** | **22/22** | **17/17** |

The truth tests exercise every sandbox feature: replicas behind a load balancer (scaleboard), a slow and a failing third party (scaleboard), a database outage (pgtasks), concurrency (shopfast race, quicknotes double submit), and the JavaScript actually served to browsers (quicknotes, nextnotes, vitestore).

On the control app, deterministic checks raise 3 leads (all suspicions for the Tester to rule out) and 2 low-severity configuration findings. One lead is real: its sessions live in memory and break with two servers.

## Static tools miss runtime bugs

`python -m study.baselines static --apps` (Semgrep `p/javascript` + `p/secrets`, Gitleaks):

| App | Planted bugs flagged | What the tools reported |
| --- | --- | --- |
| quicknotes | 0/5 | nothing |
| shopfast | 1/6 (open CORS) | 1 rule |
| scaleboard | 0/3 | 8 Semgrep rules: 6 cookie settings, a hardcoded session secret, a path-join warning |
| pgtasks | 0/4 | nothing (the SQL injection in a template literal was not flagged) |
| nextnotes | 0/3 | nothing (Gitleaks missed the OpenAI-style key in the committed `.env`) |
| vitestore | 1/1 (service-role JWT in the committed `.env`) | 1 Gitleaks rule |
| cleanapp | — | nothing |
| **Total** | **2/22** | |

## Full scans

`python -m bench.run scan` needs an API key. It will add recall, the oracle fix rate (truth tests passing after ProofPR's fixes), unmatched findings and cost per app.
