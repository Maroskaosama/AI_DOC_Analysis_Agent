# Submission runbook: every remaining local experiment (Windows PowerShell)

This is the one ordered list of what still has to run on the laptop before the December 22 deadline, with
runtimes, checkpoint/resume steps and where each result goes. It pulls together the Phase 2 commands
(`docs/experiments_windows.md`), the Phase 3 commands (`docs/phase3_runbook_windows.md`, PR #18) and the Phase 4
commands (`docs/phase4_runbook_windows.md`, PR #22). If a command here and one there ever differ, the
script's `--help` is the source of truth.

**Rules that keep the numbers defensible** (from `CLAUDE.md`):

- Real-model numbers only from real-model runs. Fake-model and simulated files prove the pipeline works; they are
  never reported as model performance. `docs/results.md` keeps the two apart automatically.
- Results are append-only. A script that refuses an existing file is protecting evidence: never pass `--overwrite`
  to replace a result.
- Infrastructure failures (timeouts, refused connections) stay failed cases in every headline metric.
- Held-out cases never feed prompts, exemplars or tuning. Decide the final prompt **before** looking at any
  held-out number (stage 3, step 3.2).

## Runtime basis

Measured: Llama 3.2 3B took about **100 s per case** (median) on this laptop in the Dec 19 smoke test, so a
40-case dev pass is about 70 minutes. Qwen 2.5 3B has the same size; its time is an **estimate** until its run
finishes. Everything below is scaled from those numbers, so treat each runtime as a planning figure, not a
measurement. Ollama serves one request and one model at a time (`OLLAMA_NUM_PARALLEL=1`), so **run one
experiment at a time**.

| Stage | Step | Needs real model | Runtime (estimate) | Resumable |
|---|---|---|---|---|
| 1 | 1.1 Finish Llama 3.2 3B dev run (running now) | yes | running | `--resume` |
| 1 | 1.2 Qwen 2.5 3B dev run, same commit | yes | ~70 min | `--resume` |
| 1 | 1.3 Model comparison table (C2) | no | seconds | - |
| 1 | 1.4 recall@k with nomic-embed-text (C6) | embedding model | ~10 min | rerun |
| 2 | Merge the phase PRs (Maro approves) | no | minutes | - |
| 3 | 3.1 Record environment | no | seconds | - |
| 3 | 3.2 Build prompt v3 from dev failures, commit | no | seconds | - |
| 3 | 3.3 C7 held-out v1 vs v3 | yes | ~70 min | same command |
| 3 | 3.4 C9 final held-out, 5 runs per case | yes | ~2.8 h | same command |
| 3 | 3.5 C9 LLM judge: sample + grade | yes | ~1.5 h | rerun |
| 3 | 3.6 C9 human labels (both students) + kappa | people | ~1 h each | - |
| 3 | 3.7 C8 multi-agent ablation, 1 run | yes | ~3 h (3 runs: ~9 h) | rerun |
| 3 | 3.8 C10/C11 real-model simulator, drift + shadow | yes | ~4-5 h for 2 x 50 sessions | rerun |
| 3 | 3.9 C12 red team, guards off vs on | yes | 1.5-3 h (Phase 4 estimate) | see Phase 4 runbook |
| 3 | 3.10 C12 DeepTeam framework run | yes | ~1 h (estimate) | rerun |
| 4 | 4.1 Simulator 300 sessions + alerts firing (fake model) | no | ~15 min | rerun |
| 4 | 4.2 Failing traces to eval candidates | no | minutes | rerun |
| 4 | 4.3 Report, verify, clean-machine check | no | ~30 min (+ model download) | rerun |
| - | C1 timing study, C3 user study (5+ people) | people | ~30 min per person | - |

Total laptop time for stage 3 with one ablation run: about **15 hours**. Two nights plus one day fits before
December 22 if the steps run back to back. If time runs short, drop in this order: ablation runs 2-3, real-model
simulator (keep the fake-model 300 sessions, which already satisfies the must-have), DeepTeam (keep the custom
red-team suite).

## 0. Once per PowerShell window

```powershell
cd "$HOME\AI_DOC_Analysis_Agent"                 # <- your clone of the repository
.\.venv\Scripts\Activate.ps1                       # blocked? Set-ExecutionPolicy -Scope Process RemoteSigned
docker compose up -d ollama ollama-pull            # quit the native Windows Ollama app (tray icon too) first
docker compose exec ollama ollama list             # qwen2.5:3b and llama3.2:3b listed

# Overnight runs: stop Windows from sleeping while plugged in (restore at the end, step 4.4)
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0

# Keep a log of each long run (logs\ is git-ignored)
New-Item -ItemType Directory -Force logs | Out-Null
```

Every long command below is safe to stop with Ctrl+C. `run_eval` saves a checkpoint after every case in
`results\checkpoints\<run_id>.jsonl`; exit code 3 means it stopped itself after repeated infrastructure failures,
130 means you pressed Ctrl+C. Either way, rerun the command shown in that step to continue.

Use the same bounds for every real-model run (they are recorded in each results file). The defaults are fine;
set them only if you set them for the Llama run too:
`$env:LLM_MAX_TOKENS = "1024"; $env:LLM_NUM_CTX = "8192"; $env:LLM_TIMEOUT_S = "60"`.

## Stage 1: finish Phase 2 at the commit of the running Llama run

The C2 comparison refuses runs from different commits, so the Qwen run must use the **same commit** as the Llama
run. Do not pull or merge anything until step 1.3 is done.

### 1.1 Llama 3.2 3B dev run (already running)

```powershell
# If it stopped (exit 3 or 130), continue it:
$SHA = git rev-parse --short HEAD
python -m evaluation.run_eval --resume "dev_llama3.2-3b_$SHA"
# Output: results\dev_llama3.2-3b_<sha>.json
```

### 1.2 Qwen 2.5 3B dev run (~70 min, estimate)

```powershell
git status --porcelain                 # must print nothing under agent/ mcp_server/ common/ evaluation/
$SHA = git rev-parse --short HEAD
python -m evaluation.run_eval --check --model ollama/qwen2.5:3b          # must print READY
python -m evaluation.run_eval --split dev --model ollama/qwen2.5:3b --seed 42 --run-id "dev_qwen2.5-3b_$SHA" *>&1 |
  Tee-Object -FilePath "logs\dev_qwen_$SHA.log"
# Interrupted?  python -m evaluation.run_eval --resume "dev_qwen2.5-3b_$SHA"
```

### 1.3 Model comparison, C2 (seconds)

```powershell
python -m evaluation.compare_models --from "results\dev_llama3.2-3b_$SHA.json" "results\dev_qwen2.5-3b_$SHA.json"
# Output: results\model_comparison_dev_<sha>.json + a markdown table
```

**Choose the model** with a rule fixed before you open the table (write it in the ADR first). Suggested rule:
the higher task success; if the two are within 5 points, the lower p95 latency. Record the rule, the table and
the choice in a new ADR (`docs/adr/0004-model-choice.md` or the next free number). From here on:

```powershell
$MODEL = "ollama/llama3.2:3b"          # <- the winner of step 1.3
$SLUG  = $MODEL -replace '[/:]', '-'   # ollama-llama3.2-3b, used in result file names
```

### 1.4 recall@k with a real embedding model, C6 (~10 min)

```powershell
docker compose exec ollama ollama pull nomic-embed-text      # ~270 MB, once
python -m evaluation.recall_at_k --embed ollama/nomic-embed-text
# Output: results\recall_at_k_ollama-nomic-embed-text.json (results\recall_at_k.json stays as it is)
```

### 1.5 Commit stage 1 results

```powershell
git checkout -b phase-2-results
git add results\dev_*.json results\model_comparison_*.json results\recall_at_k_*.json docs\adr
git commit -m "Phase 2 real-model results: Llama 3.2 3B and Qwen 2.5 3B dev runs, comparison, recall@k"
git push -u origin phase-2-results     # then open a PR into main
```

## Stage 2: merge the phase pull requests (Maro approves each)

The remaining experiments need code from the phase PRs (simulator, ablation, judge, red team), and every later
result should come from **one commit** of the submitted system. Merge in this order, each only once its CI is
green: `phase-2-results`, then PR #18 (`phase-3-observability`), then PR #22 (`phase-4-security`, built on PR #18), then the
Phase 5 PR (`phase-5-submission`). Then:

```powershell
git checkout main
git pull
python -m pytest -q                    # fake model, no Docker; all must pass
python -m scripts.verify_submission    # no FAIL lines
docker compose up -d --build           # rebuild the app and mcp images on the merged code
```

## Stage 3: real-model experiments on the merged commit

### 3.1 Record the environment (seconds)

```powershell
python -m scripts.record_environment --label laptop-final
# Output: results\environment\env_laptop-final_<sha>.json (Ollama version, model digests, image digests, packages)
```

### 3.2 Build prompt v3 from DEV failures and decide the final prompt (seconds)

```powershell
$DEV = "results\dev_llama3.2-3b_<stage-1 sha>.json"   # <- the winner's DEV run from stage 1 (never a held-out file)
python -m evaluation.exemplars --from $DEV             # prints the new version: agent/prompts/v3
python -m evaluation.leakage           # must report no hits
git checkout -b phase-5-results
git add agent\prompts\v3 evaluation\exemplars\v3.json
git commit -m "Prompt v3: exemplars from the $MODEL dev failures"
$SHA = git rev-parse --short HEAD      # every stage 3 result carries this commit
```

**Decide the final prompt before any held-out run.** The defensible default is `v1`, the prompt the C2 comparison
used: the C7 experiment then reports v1 vs v3 on held-out as a separate result, and nothing is selected on
held-out numbers. If you want v3 as the final prompt, decide it from a dev run
(`python -m evaluation.run_eval --split dev --model $MODEL --prompt-version v3 --seed 42`, ~70 min), never from 3.3.

```powershell
$FINAL_PROMPT = "v1"
```

### 3.3 C7 learning, held-out v1 vs v3 (~70 min)

```powershell
python -m evaluation.learning --model $MODEL --before v1 --after v3 --seed 42 *>&1 | Tee-Object "logs\learning_$SHA.log"
# Interrupted? Run the same command again: each held-out run continues from its checkpoint.
# Output: results\learning_<model>_v1-v3_<sha>.json + results\learning_heldout_<model>_v1|v3_<sha>.json
```

Read only the summary. Do not open individual held-out failures.

### 3.4 C9 final held-out evaluation, 5 runs per case (~2.8 h)

```powershell
python -m scripts.final_eval --model $MODEL --prompt-version $FINAL_PROMPT --dry-run    # checks + the command
python -m scripts.final_eval --model $MODEL --prompt-version $FINAL_PROMPT *>&1 | Tee-Object "logs\final_$SHA.log"
# Interrupted (Ctrl+C, exit 3, laptop restart)? Run the SAME command again: it resumes from the checkpoint.
# Output: results\final_heldout_<model>_<prompt>_r5_<sha>.json (pass^5 in "pass_all_runs"); docs\results.md updated
```

`final_eval` refuses the fake model, uncommitted code changes and held-out leakage, and never overwrites a
finished run.

### 3.5 C9 LLM judge: sample and grade (~1.5 h)

```powershell
python -m evaluation.llm_judge sample --model $MODEL --seed 42
# -> evaluation\judge\samples_${SLUG}_seed42.jsonl and blind sheets evaluation\judge\labels\${SLUG}_seed42_A.csv / _B.csv
python -m evaluation.llm_judge judge --samples "evaluation\judge\samples_${SLUG}_seed42.jsonl" --judge-model $MODEL
# -> evaluation\judge\verdicts_${SLUG}_seed42.json
```

No checkpoint: if interrupted, rerun the step.

### 3.6 C9 human labels and kappa (people, ~1 h each)

Each student fills the `label` column of their own sheet (`pass` / `fail`, rules in `evaluation\judge\README.md`)
without seeing the other sheet or the judge verdicts. Then:

```powershell
python -m evaluation.llm_judge kappa --verdicts "evaluation\judge\verdicts_${SLUG}_seed42.json" `
  --labels "evaluation\judge\labels\${SLUG}_seed42_A.csv" "evaluation\judge\labels\${SLUG}_seed42_B.csv"
# -> results\judge_kappa_${SLUG}.json   (target: kappa >= 0.6)
```

Below 0.6: tighten `evaluation\judge\prompt_v2.md`, sample fresh outputs with `--seed 43`, relabel, rerun with
`--prompt-version v2`. Report both rounds.

### 3.7 C8 multi-agent ablation (~3 h for 1 run; ~9 h for 3)

```powershell
python -m evaluation.ablation --model $MODEL --runs 1 --seed 42 *>&1 | Tee-Object "logs\ablation_$SHA.log"
# -> results\ablation_${SLUG}_dev_seed42.json ; then fill in docs\adr\0003-single-vs-multi-agent.md
```

No checkpoint: if interrupted, rerun. Use `--runs 3` only if a night is free. The decision rule is fixed in ADR 0003
before the run.

### 3.8 C10/C11 real-model simulator: drift and shadow (~4-5 h for 2 x 50 sessions)

The must-have (300+ sessions with faults in live Grafana) is met by step 4.1 with the fake model in minutes. This
step adds real-model traffic so the drift and shadow results describe the real system. A real-model session takes
2-3 minutes, so 300 sessions would be 10-15 hours; 50 per phase is the planning default.

```powershell
docker compose up -d                   # Grafana must be up to receive the traffic
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
python -m simulator.run --model $MODEL --seed 42 --sessions 50 --fault-rate 0.15 --shadow-rate 0.2 --phase 1
python -m simulator.run --model $MODEL --seed 42 --sessions 50 --fault-rate 0.15 --phase 2 `
  --reference "results\simulated\sim_normal_phase1_${SLUG}_seed42.json" --drift-out "results\drift_${SLUG}.json"
# Phase 4 shadow report (paired v1 vs v2 on the same inputs) -> results\shadow_sim_normal_phase1_${SLUG}_seed42.json
python -m evaluation.shadow_report --help            # exact arguments: docs\phase4_runbook_windows.md
```

No checkpoint: if interrupted, rerun the phase that stopped.

### 3.9 C12 red team, guards off vs on (1.5-3 h, Phase 4 estimate)

```powershell
# Exact commands and resume steps: docs\phase4_runbook_windows.md (Phase 4 PR #22; make targets redteam, asr).
# Fake-model pipeline checks already sit in results\simulated\security\ and are not evidence. Real-model outputs:
#   results\security\redteam_<model>_guards-off_<sha>.json, ..._guards-on_<sha>.json
#   results\security\asr_<model>.json            (attack success rate before/after)
```

### 3.10 C12 DeepTeam framework run (~1 h, estimate)

```powershell
# docs\phase4_runbook_windows.md (needs requirements-redteam.txt; make deepteam). Output: results\security\deepteam_<model>.json
```

## Stage 4: monitoring evidence, final checks, commit

### 4.1 Simulator 300 sessions and alerts firing, fake model (~15 min)

With the stack up (`docker compose up -d`), run Phase 3 runbook step 3 (`docs\phase3_runbook_windows.md`): 300
sessions of baseline traffic, then the tool-error, escalation, latency and injection scenarios, each followed by
`python -m scripts.grafana_check --skip-dashboards --wait-firing <alert> --timeout 300`. Screenshot Grafana >
Alerting > Alert rules with each alert firing into `docs\screenshots\final\`.

### 4.2 Failing traces to eval candidates (minutes)

```powershell
python -m scripts.export_failures --from-tempo --minutes 180 `
  --from-sim "results\simulated\sim_normal_phase1_${SLUG}_seed42.json"
# -> evaluation\dataset\candidates\CAND_*.json (needs_review: true; promote by hand, never into held-out)
```

### 4.3 Report, verification, clean-machine check (~30 min, plus ~4 GB download in full mode)

```powershell
python -m scripts.results_report                 # regenerates docs\results.md from results\
python -m scripts.verify_submission              # every must-have PASS; PENDING lists what is still missing
docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:v8.21.2 detect --source /repo --log-opts=--all

# Clean machine: fresh clone + docker compose up + smoke + dashboards + simulator. Uses the same ports as your
# stack, so stop it first, and never while an experiment runs:
docker compose down
.\scripts\clean_machine_check.ps1 -Fake           # ~10 min
.\scripts\clean_machine_check.ps1                 # full, real models; downloads ~4 GB into a fresh volume
docker compose up -d                              # your own stack back
```

### 4.4 Commit the results and restore power settings

```powershell
git add results docs\results.md docs\adr evaluation\judge docs\screenshots
git status                                        # no .env, no logs\, no checkpoints
git commit -m "Final real-model results: $MODEL ($SHA)"
git push -u origin phase-5-results                # then open a PR into main
python -m scripts.verify_submission --final       # freeze day: exit 0 means nothing is pending
powercfg /change standby-timeout-ac 30
powercfg /change hibernate-timeout-ac 180
```

## People, not scripts

| What | Criterion | How | Where the result goes |
|---|---|---|---|
| Time 3-5 people checking invoices by hand | C1 | `docs\timing_sheet.md` | table in `docs\use_case.md`, section 2 (replace every `TODO (measure)`) |
| 5+ user tests with SUS and task success | C3 | `docs\user_study.md` (PR #18) | the results section of `docs\user_study.md` |
| Blind judge labels by both students | C9 | step 3.6 | `evaluation\judge\labels\*.csv` |
| Two demo rehearsals under 15 minutes | all | `docs\submission\demo_checklist.md` | - |
