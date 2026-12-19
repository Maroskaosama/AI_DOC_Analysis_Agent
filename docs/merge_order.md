# Integration and merge order for the open PRs (Dec 19 2026)

**Nothing is merged without the team's approval.** This is the order that keeps every PR's diff reviewable and
every committed result reproducible. Checked on Dec 19 against the branch heads below.

## The open PRs

| PR | Branch → base | Built on | What it adds | Waits for |
| --- | --- | --- | --- | --- |
| #18 | `phase-3-observability` → `main` | `main` (`2c6bccd`) | Observability, simulator, judge, ablation (C8, C10) | the Qwen results and comparison files committed (M1) |
| #22 | `phase-4-security` → `main` | `phase-3-observability` | Guards, red team, MAESTRO, RCAs 0001-0005, drift, shadow, feedback (C11, C12) | #18 |
| #23 | `claude/project-thread-zrt1fx` → `phase-4-security` | `phase-4-security` | Llama before/after, RCA 0006, C6 real-embedding results, ADR 0004 retrieval change, consolidated results, C1 baseline, ADR 0005, runbook | #22; ADR 0004 regression check (M3); Qwen files (M1) |
| #21 | `phase-5-submission` → `main` | `main` (`2c6bccd`), independent of #18/#22 | Submission checks, final eval script, results report, demo runbook (C9 caps, packaging) | #18, #22, #23 |

Trial merge on a scratch clone (Dec 19, PR heads `f4c233c`, `20dc919`, `47fd6c2`, `c48b113`): `main` + #18 + #22 +
#23 + #21, in that order, merges with **no conflicts**. On the merged tree: `pytest -q` 421 passed, 2 skipped;
`python -m scripts.verify_submission` 40 pass, 0 fail, 10 pending (real-model and people items); `python -m
scripts.results_report --check` reports `docs/results.md` stale (expected: regenerate it in step 4).

## Order

0. **Before any merge:** the Qwen 2.5 3B dev run has finished; commit its results file and the comparison file
   to #23 unchanged (`docs/experiments/runbook_windows.md`, M1), and run the dev-only steps M2-M4 on #23's code
   (the paired test, the ADR 0004 regression check and the prompt choice). #21 changes no runtime code
   (`agent/`, `mcp_server/`, `common/`, `document_processing/`, `app/`: empty diff against `main`), so #23's code is
   the final runtime code and the dev decisions made on it hold after the merge.
1. **#18 (Phase 3) into `main`.** It is the base of #22. Merge commit (not squash), so #22's history still
   contains it and its diff shrinks to Phase 4 only.
2. **#22 (Phase 4) into `main`.** After step 1 its diff against `main` is Phase 4 only. Merge commit.
3. **#23 into `main`.** GitHub retargets #23 to `main` when `phase-4-security` is merged and deleted; if the branch
   is kept, change the base to `main` by hand. Its diff is then this PR only. Before merging, decide ADR 0004:
   approved by the team on Dec 19 subject to the real-model regression check (M3):
   - check passes: merge as is (title context on by default);
   - check fails: merge with `RETRIEVAL_TITLE_CONTEXT=false` in `.env.example`/compose, or drop that one commit.
4. **#21 (Phase 5) last.** Merge `main` into `phase-5-submission` first (no conflicts expected), then update
   `docs/submission/rubric_evidence.md` with the C1, C2 and C6 rows from `docs/experiments/results_consolidated.md`
   (they live on that branch), regenerate the results report (`python -m scripts.results_report`: on the merged tree it is stale
   because #22 and #23 add results files), run `python -m scripts.verify_submission` and `python -m
   scripts.results_report --check`, and merge.
5. **Freeze.** Tag the merge commit (for example `final-freeze`), then run the final held-out evaluation (M10: v1
   and the chosen prompt, 5 runs per case) on that commit only.

## Blockers before merging (Dec 19)

| # | Blocker | Blocks | Who |
| --- | --- | --- | --- |
| 1 | Qwen results file and `model_comparison_dev_2c6bccd.json` not in any PR: C2 numbers, ADR 0005 and RCA 0007 cannot be verified | #23 | team: upload or commit (M1) |
| 2 | ADR 0004 real-model regression check not run | #23 (retrieval default) | team laptop (M3) |
| 3 | Prompt choice on dev (v1 vs v3) not made, so the configuration is not frozen | freeze, M10 | team laptop (M4) |
| 4 | Rubric evidence map on #21 still has the old C1/C2/C6 rows; `docs/results.md` stale on the merged tree | #21 | Phase 5 branch (step 4) |
| 5 | Final approval to merge | all | team |

Not blocking the merge, but blocking full marks: ablation (C8), red team on the real model (C12), judge kappa (C9),
5 app testers (C3; the C1 baseline has 4 manual testers, which C1 accepts), held-out 5 runs (C7, C9).

## Rules for every merge

- CI green on the PR head (secrets, tests, eval-gate, redteam, compose).
- Merge commits, not squash or rebase: results files store the commit that produced them, and a rewritten
  history would orphan those commits.
- No `--overwrite` of any results file; each PR only adds files under `results/`.
- After each merge, `pytest -q` and `make eval-gate` on `main` before the next one.

## Why this order

- #18 → #22 → #23 is a stack: each PR's base is the previous branch. Merging bottom-up keeps each review small.
- #21 is independent of the stack but documents and checks files that #18, #22 and #23 add (dashboards, security
  results, RCAs, results report), so its checks are only meaningful on top of them.
- Merging #23 before ADR 0004 is decided would change production retrieval; the flag lets the team merge the
  analysis without the behaviour change.
