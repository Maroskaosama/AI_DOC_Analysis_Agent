# Submission runbook (Windows PowerShell)

**The experiments runbook is [`docs/experiments/runbook_windows.md`](../experiments/runbook_windows.md)** (PR #23):
mandatory steps M1-M10 and optional O1-O4 in order, with the freeze on dev data before held-out. The remaining
model runs M7 and M10 (M6 is done) can run on any GPU or the laptop CPU:
[`docs/experiments/runbook_portable.md`](../experiments/runbook_portable.md) (Colab variant:
[`runbook_colab.md`](../experiments/runbook_colab.md)). M8 (user study, kit in `docs/user_study_kit/`) and M9
(simulator and alerts) run on the laptop with Docker. Open items and live-check rehearsals:
[`docs/experiments/readiness_dec20.md`](../experiments/readiness_dec20.md). This page does not repeat those commands. It adds
only the Phase 5 checks that run before and after the merge, and maps each rubric line to its step.

## What is already done (do not rerun)

| Done | Evidence |
|---|---|
| C1 human baseline, 4 testers | `results/c1_baseline_20261219T145144Z.json` (PR #23) |
| Llama 3.2 3B and Qwen 2.5 3B dev runs at `2c6bccd`, model comparison, paired test (M1, M2) | `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json`, `results/model_comparison_dev_2c6bccd.json`, `results/drift_runs_dev_llama3.2-3b_..._vs_dev_qwen2.5-3b_....json`, RCA 0007 (PR #23) |
| M3 retrieval regression check on dev (Qwen, title on, 92.5%) | `results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json` and its paired drift_runs file (PR #23) |
| C6 recall@k with real embeddings, fresh-query check | `results/recall_at_k_ollama-nomic-embed-text.json`, `results/retrieval_fresh_check.json` (PR #23) |
| Fake-model 300-session simulator run, every CI check | `results/simulated/` (PR #18) |

## Mandatory vs optional, by rubric line

| Rubric line | Step in the experiments runbook | Mandatory? |
|---|---|---|
| C2 model comparison and choice (ADR 0005, accepted) | M1, M2, M3 (done) | yes |
| C6 retrieval decision confirmed on a real model (ADR 0004, accepted) | M3 (done) | yes |
| C7 prompt chosen on dev (v3) | M4 and the freeze (done) | yes |
| C8 single vs multi-agent ablation | M5 (done, 3 runs) | yes |
| C12 red team ASR, guards off and on (custom suite) | M6 (done, PR #23 f0a24d6) | yes |
| C12 a rubric-named framework (DeepTeam), guards off and on | M6 (done, PR #23 f0a24d6) | yes: the C12 full-marks text names Garak, PyRIT or DeepTeam |
| C9 LLM judge vs two students, kappa | M7 | yes |
| C9 "evals in CI block regressions", shown live | `docs/submission/demo_checklist.md` check 6 (after the merges and branch protection) | yes |
| C3 user study, 5+ testers | M8 (kit: `docs/user_study_kit/`): done Dec 22 | no |
| Must-have: 300 sessions live in Grafana, C10 alerts firing | M9 (fake model, just before the demo) | yes |
| C7 before/after and C9 final numbers on held-out, 5 runs per case | M10 (done Dec 22 at `c504cc2`) | yes |
| C10/C11 real-model shadow and failing traces | O3, O4 | no (met on the fake model) |

## Decisions made on dev data only (before anything touches held-out)

Frozen Dec 19 in `docs/frozen_config.md` (PR #23, runtime commit `059f78d`; later commits change only docs, scripts, tests and results) before M10, so nothing is selected on held-out numbers:

- model: `qwen2.5:3b` (C2, dev; ADR 0005)
- retrieval: BM25 + title (`RETRIEVAL_TITLE_CONTEXT=true`), accepted after the M3 dev run (ADR 0004)
- prompt version: v3, from M4 on dev (39/40 vs 37/40 for v1; McNemar p = 1.0 without DOC_023)
- guards on; `LLM_MAX_TOKENS` / `LLM_NUM_CTX` as in `.env.example`; judge prompt v1

After the freeze, M10 only measures. If its numbers disappoint, they are reported as they are.

If M10 (both arms, 5 runs) does not fit in the time left, the experiments runbook allows running only the chosen
prompt with 5 runs per case. `scripts/final_eval.py` is that run with the guards built in (it refuses the fake
model, uncommitted code and held-out leakage, and the same command resumes):

```powershell
python -m scripts.final_eval --model ollama/qwen2.5:3b --dry-run    # frozen prompt (v3) by default; checks, prints the command
python -m scripts.final_eval --model ollama/qwen2.5:3b
```

## Phase 5 checks around the merge

Merge order and its checks: `docs/merge_order.md` (PR #23): #18, then #22, then #23, then #21, each after Maro's
approval and green CI.

### Before approving the merge (in the PR #23 folder, seconds)

```powershell
python -m pytest -q
python -m scripts.verify_submission          # no FAIL; PENDING lists what is still missing
```

### Step 4 of the merge order: update this branch (Claude does it on request)

Merge `main` into `phase-5-submission`, refresh the C1, C2 and C6 rows of `docs/submission/rubric_evidence.md`,
regenerate `docs/results.md` (`python -m scripts.results_report`), then `python -m scripts.results_report --check`
and `python -m scripts.verify_submission`.

### After M10, before the demo (on merged `main`, ~30 min plus a ~4 GB download in full mode)

```powershell
python -m scripts.record_environment --label laptop-final      # Ollama version, model and image digests
# On whichever machine runs M10 (teammate GPU, Colab or laptop), run the same command first with its own --label
python -m scripts.results_report                                # docs\results.md from every results file
python -m scripts.verify_submission --final                     # exit 0 = nothing pending
docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:v8.21.2 detect --source /repo --log-opts=--all

# Fresh clone + docker compose up + cited answer + dashboards + simulator. It uses the same ports as your
# stack, so stop the stack first, and never run this while an experiment is running.
docker compose down
.\scripts\clean_machine_check.ps1 -Fake          # ~10 min
.\scripts\clean_machine_check.ps1                # full, real models; downloads ~4 GB into a fresh volume
docker compose up -d
```

Commit the new results files unchanged with `docs\results.md`, then rehearse `docs/submission/demo_checklist.md`
twice.

### People, not scripts

| What | Criterion | Where |
|---|---|---|
| 5+ user tests | C3 | done (M8, Dec 22, six participants; SUS not collected); `docs/user_study_report.md` |
| Blind judge labels by both students | C9 | M7 |
| Two timed demo rehearsals under 15 minutes | all | `docs/submission/demo_checklist.md` |
