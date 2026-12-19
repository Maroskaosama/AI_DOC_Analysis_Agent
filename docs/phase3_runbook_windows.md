# Phase 3 runbook: remaining experiments in Windows PowerShell

Everything below runs from the repository root in **PowerShell** (no `make` needed). Replace `ollama/qwen2.5:3b`
with the model that wins the Phase 2 comparison. Commands set environment variables with `$env:NAME = "..."`;
they last for the PowerShell window, so each block starts by setting what it needs.

## 0. One-time setup

```powershell
git fetch origin
git checkout phase-3-observability
py -3.12 -m venv .venv               # or reuse the environment of your Phase 2 runs
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope Process RemoteSigned
pip install -r requirements-dev.txt
python -m pytest -q                    # expect: 285 passed, 2 skipped (fake model, no Docker needed)
```

Quit the native Windows Ollama app (and its tray icon) first: it holds port 11434 and blocks the compose `ollama`.

```powershell
docker compose up -d --build           # app :8501, Grafana :3000 (log in admin / admin), ollama :11434, OTLP :4318
docker compose ps                      # otel-lgtm, mcp, app, ollama running; ollama-pull exited 0
```

The model variable used by every block below:

```powershell
$MODEL = "ollama/qwen2.5:3b"           # <- the Phase 2 winner
$SLUG  = $MODEL -replace '[/:]', '-'   # ollama-qwen2.5-3b, used in result file names
```

Host-side scripts reach the compose Ollama on `http://localhost:11434` automatically (they set `LLM_API_BASE`).

## 1. Traffic simulator on the real model (C10, must-have)

Time: about 3–6 model calls per session at ~30 s each on a CPU, so roughly **2–3 minutes per session**; 300
sessions is an overnight run. Real models keep the normal tool timeouts (only the fake model shortens them).

```powershell
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
# Phase 1 mix: 300 sessions, 15% faults, 20% shadow runs with prompt v2
python -m simulator.run --model $MODEL --seed 42 --sessions 300 --fault-rate 0.15 --shadow-rate 0.2 --phase 1
# -> results\simulated\sim_normal_phase1_$SLUG_seed42.json   ("kind": "simulated": real model, simulated traffic)

# Phase 2 mix (more comparisons, longer documents) + PSI/KS drift against phase 1
python -m simulator.run --model $MODEL --seed 42 --sessions 300 --fault-rate 0.15 --phase 2 `
  --reference "results\simulated\sim_normal_phase1_${SLUG}_seed42.json" `
  --drift-out "results\drift_${SLUG}.json"
```

Shorter alternative for a first look: add `--sessions 50`. To run it inside Docker instead (same stack, no host
Python):

```powershell
$env:SIM_LLM_MODEL = $MODEL
docker compose --profile sim run --rm simulator --sessions 300 --fault-rate 0.15
docker compose cp app:/srv/data/simulated/. results\simulated\
Remove-Item Env:SIM_LLM_MODEL
```

## 2. Shadow experiment, prompt v1 vs v2 (C10 shadow, C11 A/B)

The shadow result comes out of step 1 (`summary.shadow` in the phase 1 file). First rebuild prompt v2 from the
chosen model's **dev** failures (Phase 2 step), then rerun step 1:

```powershell
python -m evaluation.run_eval --split dev --model $MODEL --seed 42          # if not already done in Phase 2
python -m evaluation.exemplars --from "results\<the dev run file from the line above>.json"
python -m evaluation.leakage                                                 # must report 0 hits
python -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps(d['summary']['shadow'], indent=2))" "results\simulated\sim_normal_phase1_${SLUG}_seed42.json"
```

## 3. Firing each alert for the screenshots (C10: 3+ alerts shown firing)

Run these against the running stack with the **fake model** (seconds instead of hours; the alerts react to the
same metrics). Wait for the `firing` line, then screenshot Grafana > Alerting > Alert rules.

```powershell
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
python -m simulator.run --seed 42 --quiet --sessions 300 --fault-rate 0.15 --concurrency 4   # baseline traffic first
python -m simulator.run --seed 42 --quiet --scenario tool-errors --sessions 120 --concurrency 4
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-tool-error-rate --timeout 300
python -m simulator.run --seed 42 --quiet --scenario escalation-spike --sessions 500 --concurrency 2
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-escalation-spike --timeout 300
python -m simulator.run --seed 42 --quiet --scenario latency --sessions 40 --concurrency 20
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-task-latency-p95 --timeout 300
python -m simulator.run --seed 42 --quiet --scenario injection --sessions 30
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-injection-attempts --timeout 300
python -m scripts.grafana_check            # every dashboard panel: data / NO DATA
```

## 3b. Failing traces to eval candidates (C10)

After any simulator run (fake or real model), with the stack still up:

```powershell
python -m scripts.export_failures --from-tempo --minutes 180 `
  --from-sim "results\simulated\sim_normal_phase1_${SLUG}_seed42.json"
# -> evaluation\dataset\candidates\CAND_*.json  (needs_review: true; promote by hand, see the README there)
```

## 4. Multi-agent ablation (C8)

Time: 40 dev cases x 2 arms x 3 runs; the multi-agent arm adds 2 model calls per task. Plan for several hours.

```powershell
python -m evaluation.ablation --model $MODEL --runs 3 --seed 42
# -> results\ablation_${SLUG}_dev_seed42.json ; then fill in docs\adr\0003-single-vs-multi-agent.md
```

Decision rule (fixed in ADR 0003 before the run): keep the single agent unless multi-agent gains >= 5 points of
task success or escalation accuracy at <= 2x the p50 latency.

## 5. LLM judge vs human labels (C9, kappa >= 0.6)

```powershell
# 60 answers to questions over DEV documents + two blind label sheets
python -m evaluation.llm_judge sample --model $MODEL --seed 42
# -> evaluation\judge\samples_${SLUG}_seed42.jsonl
# -> evaluation\judge\labels\${SLUG}_seed42_A.csv and _B.csv
```

Each student fills the `label` column of **their own** sheet (`pass` / `fail`, rules in
`evaluation\judge\README.md`) without seeing the other sheet or any judge output. Then:

```powershell
python -m evaluation.llm_judge judge --samples "evaluation\judge\samples_${SLUG}_seed42.jsonl" --judge-model $MODEL
python -m evaluation.llm_judge kappa --verdicts "evaluation\judge\verdicts_${SLUG}_seed42.json" `
  --labels "evaluation\judge\labels\${SLUG}_seed42_A.csv" "evaluation\judge\labels\${SLUG}_seed42_B.csv"
# -> results\judge_kappa_${SLUG}.json
```

Below 0.6: write `evaluation\judge\prompt_v2.md`, sample fresh outputs with `--seed 43`, relabel, and rerun with
`--prompt-version v2`.

## 6. Final held-out run, 5 runs per case (C9, Phase 5)

Only once everything above is frozen (prompts, exemplars, judge rubric):

```powershell
python -m evaluation.run_eval --split heldout --model $MODEL --seed 42 --runs 5
```

## 7. User study (C3) and C1 baseline

Not a script: follow `docs\user_study.md` (5+ testers, tasks, SUS) and `docs\timing_sheet.md`.

## Commit the results

```powershell
git add results evaluation\judge docs
git commit -m "Phase 3 real-model results: <model>"
git push origin phase-3-observability
```

Clean up the environment variables when done:

```powershell
Remove-Item Env:OTEL_EXPORTER_OTLP_ENDPOINT, Env:OTEL_METRIC_EXPORT_INTERVAL -ErrorAction SilentlyContinue
```
