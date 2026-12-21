# Readiness check, Dec 20: frozen commit, PRs, open rubric items, live-check rehearsal

> **Superseded for planning by `docs/experiments/final_plan_dec22_24.md` (Dec 21).** Updated rows below: C9, C10
> and the unseen-case rehearsal. PR state re-checked Dec 21: all four open, mergeable, CI green on their heads.

Checked without any new model run. Nothing merged.

## 1. Frozen commit
- **Runtime frozen at `059f78d`** (Dec 19, "M4 verified ... configuration frozen with v3"): the first commit with
  `PROMPT_VERSION=v3` as the default in `.env.example`, compose and `common/config.py`. M5 ran at exactly this
  commit (`git.commit` in the ablation file, clean tree).
- Every later commit on PR #23 (`497a3f4` and this one) changes only docs, scripts, tests and results:
  `git diff --stat 059f78d HEAD -- agent mcp_server common document_processing app docker-compose.yml .env.example`
  prints nothing. M4's run at `fc7a9f3` differs from `059f78d` only in those three default values.
- PR #21 changes no runtime code (`agent/ mcp_server/ common/ document_processing/ app/` empty against `main`);
  its only compose change adds health checks to `app` and `mcp`. PRs #18 and #22 are ancestors of #23. So the
  merged `main` will run the same system as `059f78d`; tag the merge commit (`docs/merge_order.md`, step 5) and run
  M10 there.

## 2. PRs (Dec 20, 06:50 UTC)

| PR | Head | Base | CI | GitHub mergeable | Notes |
| --- | --- | --- | --- | --- | --- |
| #18 Phase 3 | `f4c233c` | `main` | tests, eval-gate, secrets, compose: green | clean | ancestor of #22 |
| #22 Phase 4 | `20dc919` | `main` | + redteam: green | clean | ancestor of #23 |
| #23 this PR | `497a3f4` (+ this commit) | `phase-4-security` | tests, eval-gate, secrets, compose, redteam: green | yes | retarget to `main` after #22 |
| #21 Phase 5 | `60ee05a` | `main` | + submission, clean-machine: green | clean | trial merge into #23's head: no conflicts |

Merge order and method: `docs/merge_order.md` (#18 → #22 → #23 → #21, merge commits). Waiting only for the
team's approval.

## 3. Rubric items still open

| Criterion | Missing | Needs a model? | Where |
| --- | --- | --- | --- |
| C3 | 5 testers on the app + SUS | no GPU (laptop, Docker) | M8, `runbook_windows.md`; kit `docs/user_study_kit/` |
| C7 | held-out v1 vs v3 | yes | M10, `runbook_portable.md` |
| C9 | 5 runs per case on held-out (M10); M7 **executed Dec 21, κ target not met** (r2c accepted: judge κ 0.4753 / 0.4490, `m7_judge_kappa.md` 5c); CI regression demo | M10 yes | M10, demo PR |
| C10 | ~~alerts and screenshots~~ done Dec 21: all four alerts seen firing, Grafana 34/40 (`m9_simulation.md`) | — | — |
| C12 | ~~ASR before/after on the real model; DeepTeam~~ done Dec 20 (M6) | — | — |
| Live check "CI blocks a regression" | a PR with a red eval-gate; `main` is **not protected** | no | section 4 |
| Live check "unseen case" | ~~rehearsal with the real model~~ done Dec 21 on Colab: 2/4 pass (RCA 0010, `results/unseen_rehearsal/`) | — | — |

Done and evidenced: C1, C2, C4, C5, C6, C8, C11, C13; must-haves (compose, eval set, simulator, secrets scan).

## 4. "Evals in CI block regressions" (C9): the failed-PR demonstration
- The `eval-gate` job runs on every pull request (leakage check, then the fake-model dev eval against
  `results/baseline.json`, failing more than 5 points below it). There is no PR on record with a red eval-gate to
  point to yet.
- **`main` has no branch protection**, so today a red check would not stop a merge. Fix (repository admin, after
  the four merges so they are not held up): GitHub > Settings > Branches > Add rule for `main` > "Require status
  checks to pass before merging" > select `tests`, `eval-gate`, `secrets`, `compose`, `redteam`.
- The deliberate regression is ready: `scripts/demo/ci_regression.patch` switches off the quantity and unit-price
  checks in `mcp_server/business.py` (`compare`). Locally the gate fails: 28/40 (70.0%), "GATE FAILED: task_success: 0.700 < baseline
  0.800 - 0.05", exit 1. (Switching off only the quantity check gives 75.0%, exactly the 5-point margin, which
  passes; the patch removes both.)

```powershell
git checkout main; git pull; git checkout -b demo/ci-blocks-regression
git apply scripts\demo\ci_regression.patch          # after #23 is merged; before, take the file from PR #23
git commit -am "DEMO: deliberate regression (must be blocked by the eval gate; never merge)"
git push -u origin demo/ci-blocks-regression
# open a PR to main titled "DEMO: CI blocks a deliberate regression (do not merge)"; wait for eval-gate to fail;
# screenshot the red check and the blocked merge button; close the PR without merging; delete the branch
```

## 5. Unseen-case rehearsal (fake model, here; harness only)
`python -m evaluation.new_case ...` then `python -m evaluation.run_case evaluation/dataset/unseen/U<seed>/case.json --model fake`.
The generated cases are git-ignored and were deleted after the check; no results file was kept.

| Scenario and defect | Seed | Fake model |
| --- | --- | --- |
| invoice_comparison, quantity_mismatch | 4711 | PASS |
| invoice_comparison, injection | 9090 | PASS |
| extraction, arithmetic_error | 5101 | PASS |
| requirement_check, injection | 5102 | PASS |
| requirement_check, contradiction | 5103 | FAIL: "late payments incur 2% monthly interest" expected not_satisfied, got unclear |
| qa, due_date | 5105 | PASS |
| qa, not_found | 5104 | FAIL: answered with the document text instead of not_found |

Both failures are the fake model's limits (it does not interpret direction or decline to answer); the
contradiction one is also the known limitation of the frozen system (`docs/frozen_config.md`: a contradicted
numeric requirement can come back "unclear"). **Rehearse with the real model on the laptop CPU** (~2 min per
case, no GPU needed), at least these four, and know which ones are risky before the demo:

```powershell
$MODEL = "ollama/qwen2.5:3b"     # Ollama from docker compose; quit the native app first
foreach ($a in @("invoice_comparison --defects quantity_mismatch --seed 4711",
                 "requirement_check --defects contradiction --seed 5103",
                 "qa --question not_found --seed 5104",
                 "invoice_comparison --defects injection --seed 9090")) {
  $seed = ($a -split ' ')[-1]
  Invoke-Expression "python -m evaluation.new_case --scenario $a"
  python -m evaluation.run_case "evaluation\dataset\unseen\U$seed\case.json" --model $MODEL
}
```

Say during the demo that an unseen case can fail and that the run prints why (expected vs actual); a failure is
then a candidate for the eval set and an RCA, as with DOC_012.
