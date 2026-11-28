# Phase 4 — Study

**When:** February 2027
**Gate:** the results table is complete: every metric in ARCHITECTURE.md section 10, for ProofPR and both baselines.
**Depends on:** Phase 2 gate passed (all 6 categories scored).

## Goal

Measure how well ProofPR works on real vibe-coded apps. This becomes the results chapter of the report and the launch post.

## Tasks

### Dataset
- [ ] Find 100 public vibe-coded JavaScript repos (discovery done: 288 candidates, 50 permissive-licence app repos in study/repos.draft.csv)
- [x] Keep only repos whose licence allows running the code (commit recording happens in each scan record)
- [ ] Freeze the list in `study/repos.csv`

### Runs
- [ ] Scan every repo only inside our sandbox; never touch the live sites
- [ ] Study mode: report only, no PRs on other people's repos
- [ ] Record boot rate, findings, proofs, fixes, cost and time per repo

### Manual review
- [ ] Two reviewers label every proven finding as real or not real
- [ ] Settle disagreements together; record the agreement rate

### Baselines and ablation
- [x] Static baseline: Semgrep plus Gitleaks (run on the benchmark: 2/18; study repos pending)
- [ ] LLM-only baseline: a reviewer with no runtime proof (code ready; needs the API key)
- [ ] Ablation: ProofPR without the Verifier (`--no-verifier` ready; needs the API key)

### Results
- [ ] Compute recall (seeded benchmark), precision, proof rate, fix rate, regression rate, boot rate, cost and time
- [ ] Charts for the report
- [ ] Aggregate findings by category: what vibe-coded apps get wrong most often

### Responsible disclosure
- [ ] Tell each affected repo owner privately (GitHub private vulnerability reporting where enabled)
- [ ] Publish aggregate numbers only; never name a vulnerable repo

## Deliverables

- `study/` folder: repo list, raw results, labels, scripts
- Results table and charts
- Draft of the "what vibe-coded apps get wrong" post

## Risks

- Many repos won't boot: report the boot rate honestly and fall back to static checks for those.
- API cost for 100 scans: set a per-scan spending cap and agree the total budget before starting.
