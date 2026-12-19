# Integration and merge order for the open PRs (Dec 19 2026)

**Nothing is merged without the team's approval.** This is the order that keeps every PR's diff reviewable and
every committed result reproducible. Checked on Dec 19 against the branch heads below.

## The open PRs

| PR | Branch → base | Built on | What it adds | Waits for |
| --- | --- | --- | --- | --- |
| #18 | `phase-3-observability` → `main` | `main` (`2c6bccd`) | Observability, simulator, judge, ablation (C8, C10) | the Qwen run (do not change `main` while it runs) |
| #22 | `phase-4-security` → `main` | `phase-3-observability` | Guards, red team, MAESTRO, RCAs 0001-0005, drift, shadow, feedback (C11, C12) | #18 |
| #23 | `claude/project-thread-zrt1fx` → `phase-4-security` | `phase-4-security` | Llama before/after, RCA 0006, C6 real-embedding results, ADR 0004 retrieval change, consolidated results | #22, and team approval of ADR 0004 |
| #21 | `phase-5-submission` → `main` | `main` (`2c6bccd`), independent of #18/#22 | Submission checks, final eval script, results report, demo runbook (C9 caps, packaging) | #18, #22, #23 |

Trial merge on a scratch clone (Dec 19, PR heads `f4c233c`, `20dc919`, `47fd6c2`, `c48b113`): `main` + #18 + #22 +
#23 + #21, in that order, merges with **no conflicts**. On the merged tree: `pytest -q` 421 passed, 2 skipped;
`python -m scripts.verify_submission` 40 pass, 0 fail, 10 pending (real-model and people items); `python -m
scripts.results_report --check` reports `docs/results.md` stale (expected: regenerate it in step 4).

## Order

0. **Wait for the Qwen 2.5 3B dev run to finish** (it runs on `main` at `2c6bccd`). Commit its results file and run
   the comparison (`docs/experiments/qwen_runbook_windows.md`, steps 1-2). Keep `main` unchanged until the
   comparison file exists, so both model runs and the comparison stay on `2c6bccd`.
1. **#18 (Phase 3) into `main`.** It is the base of #22. Merge commit (not squash), so #22's history still
   contains it and its diff shrinks to Phase 4 only.
2. **#22 (Phase 4) into `main`.** After step 1 its diff against `main` is Phase 4 only. Merge commit.
3. **#23 into `main`.** GitHub retargets #23 to `main` when `phase-4-security` is merged and deleted; if the branch
   is kept, change the base to `main` by hand. Its diff is then this PR only. Before merging, decide ADR 0004:
   - accept: merge as is (title context on by default);
   - not yet: merge with `RETRIEVAL_TITLE_CONTEXT=false` in `.env.example`/compose, or drop that one commit.
4. **#21 (Phase 5) last.** Merge `main` into `phase-5-submission` first (no conflicts expected), then update
   `docs/submission/rubric_evidence.md` with the C1, C2 and C6 rows from `docs/experiments/results_consolidated.md`
   (they live on that branch), regenerate the results report (`python -m scripts.results_report`: on the merged tree it is stale
   because #22 and #23 add results files), run `python -m scripts.verify_submission` and `python -m
   scripts.results_report --check`, and merge.
5. **Freeze.** Tag the merge commit (for example `final-freeze`), then run the final held-out evaluation (5 runs
   per case) on that commit only.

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
