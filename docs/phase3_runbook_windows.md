# Phase 3 runbook: remaining experiments in Windows PowerShell

Run everything from the repository root in **PowerShell**. You don't need `make`. Replace `ollama/llama3.2:3b` with
the model that wins the Phase 2 comparison. `$env:NAME = "..."` lasts only for the current PowerShell window, so
each block sets what it needs.

**Rules every script here follows (same as Phase 2):**
- Results are append-only. A run never replaces an existing results file, label sheet or verdicts file. Default
  file names carry a UTC timestamp, so every run gets a new file.
- Every finished unit of work (a simulator session, an ablation case, a judge answer, a verdict) is checkpointed
  to `results\...\checkpoints\<run_id>.jsonl`. If the laptop sleeps, crashes or you press Ctrl+C, the script
  prints the command to continue it: the same command plus `--run-id <id> --resume`. Finished work is not run
  again. A resume is refused if the arguments changed.
- Real models get a preflight check (`make llm-check`): the run stops before writing anything if Ollama isn't
  ready.
- Infrastructure failures (Ollama down, timeouts) stay failed sessions or cases in every number, and are counted
  separately under `outcomes`.
- The fake model writes to `results\simulated\` (infrastructure checks only). A real model writes to `results\`.

**Time estimates** are based on the Llama 3.2 3B smoke test, which took about **100 s per task** (median) on this
laptop (`docs/experiments_windows.md`). Ollama on a CPU answers one request at a time, so `--concurrency` doesn't
make real-model runs faster. Leave it at 1.

## 0. Setup: a second folder, so the running Phase 2 experiment is not disturbed

Your Phase 2 run reads code and prompts from its own folder, so don't `git checkout` another branch there. Use a
separate worktree:

```powershell
cd <your repo folder>
git fetch origin
git worktree add ..\aidoc-phase3 origin/phase-3-observability     # a second folder with the Phase 3 branch
cd ..\aidoc-phase3
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope Process RemoteSigned
pip install -r requirements-dev.txt
python -m pytest -q                    # expect: 345 passed, 2 skipped (fake model, no Docker, ~2 min)
```

Leave real-model Phase 3 runs until the Phase 2 run has finished. They share the one Ollama and the CPU, so
running both at once slows both and changes the Phase 2 latency numbers. Everything with the fake model (steps
1a and 3) is light and can run any time.

When Phase 2 is done, stop its stack and start this one. Quit the native Windows Ollama app and its tray icon
first:

```powershell
docker compose down                    # in the Phase 2 folder, once its run has finished
cd ..\aidoc-phase3
docker compose up -d --build           # app :8501, Grafana :3000 (admin / admin), ollama :11434, OTLP :4318
docker compose ps                      # otel-lgtm, mcp, app, ollama running; ollama-pull exited 0
$MODEL = "ollama/llama3.2:3b"          # <- the Phase 2 winner
$SLUG  = $MODEL -replace '[/:]', '-'
python -m evaluation.run_eval --check --model $MODEL       # = make llm-check: is the model pulled and loadable?
```

Every script below runs the same preflight itself. Host-side scripts reach the compose Ollama on
`http://localhost:11434` without extra setup.

## 1. Traffic simulator (C10 must-have: 300+ sessions with faults into the live stack)

### 1a. Fake model, 300 sessions: about 3 minutes (can run any time)

This meets the must-have exactly as worded: 300 sessions, injected faults, live Grafana. It was already done and
verified on Dec 18 (`results\simulated\sim_normal_phase1_fake_seed42.json`). Rerun it before the demo so the
dashboards hold fresh traffic:

```powershell
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
python -m simulator.run --seed 42 --quiet --sessions 300 --fault-rate 0.15 --concurrency 4 --phase 1
python -m simulator.run --seed 42 --quiet --sessions 300 --fault-rate 0.15 --concurrency 4 --phase 2 `
  --reference "results\simulated\sim_normal_phase1_fake_seed42.json"       # + PSI/KS drift, ~3 min
```

### 1b. Real model: about 2 minutes per session (100 s, plus a shadow run on 20% of sessions)

| Sessions | Estimated time | Use |
| --- | --- | --- |
| 60 | about 2 h | real latency and shadow numbers (12 shadow pairs); recommended if time is short |
| 300 | about 10 h (overnight) | the full must-have on the real model |

```powershell
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
$env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
python -m simulator.run --model $MODEL --seed 42 --sessions 60 --fault-rate 0.15 --shadow-rate 0.2 --phase 1 `
  --run-id "sim_normal_phase1_${SLUG}_seed42_n60"
# -> results\sim_normal_phase1_<slug>_seed42_n60.json   ("kind": "simulated": real model, simulated traffic)
# if it stops: the same line + --resume   (it prints the exact command)
```

Optional drift on the real model, phase 2 mix against the file above (about 2 h for 60 sessions):

```powershell
python -m simulator.run --model $MODEL --seed 42 --sessions 60 --fault-rate 0.15 --phase 2 `
  --run-id "sim_normal_phase2_${SLUG}_seed42_n60" --reference "results\sim_normal_phase1_${SLUG}_seed42_n60.json"
```

The reference must use the same model. The simulator and `simulator.drift` refuse to compare runs from different
models, because that measures the model change, not the traffic.

## 2. Shadow experiment, prompt v1 vs the next version (C10 shadow, C11 A/B)

The shadow result comes from step 1b (`summary.shadow` in the results file). The default shadow prompt is v2.
To test a version built from the chosen model's dev failures (v3, via `make exemplars FROM=...` in Phase 2), add
`--shadow-version v3` to the step 1b command.

```powershell
python -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps(d['summary']['shadow'], indent=2))" "results\sim_normal_phase1_${SLUG}_seed42_n60.json"
```

## 3. Firing each alert for the screenshots (C10: 3+ alerts shown firing), about 15 minutes, fake model

The alerts react to the same metrics whatever the model, so the fake model fires them in minutes. Wait for the
`firing` line, then screenshot Grafana > Alerting > Alert rules.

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

### 3b. Failing traces to eval candidates (C10), about 1 minute

```powershell
python -m scripts.export_failures --from-tempo --minutes 180 --from-sim "results\sim_normal_phase1_${SLUG}_seed42_n60.json"
# -> evaluation\dataset\candidates\CAND_*.json  (needs_review: true; promote by hand, see the README there)
```

## 4. Multi-agent ablation (C8)

40 dev cases x 2 arms. The single agent takes about 100 s per case. The multi-agent arm adds a review and a
supervise call, about 160 s per case.

| Runs | Estimated time |
| --- | --- |
| `--runs 1` | about 3 h |
| `--runs 3` | about 9 h (overnight) |

```powershell
python -m evaluation.ablation --model $MODEL --runs 1 --seed 42 --run-id "ablation_${SLUG}_dev_seed42_r1"
# -> results\ablation_<slug>_dev_seed42_r1.json ; then fill in docs\adr\0003-single-vs-multi-agent.md
# if it stops: the same line + --resume
```

Decision rule, fixed in ADR 0003 before the run: keep the single agent unless the multi-agent arm gains at least 5
points of task success or escalation accuracy, at no more than 2x the p50 latency.

## 5. LLM judge vs human labels (C9, kappa >= 0.6)

| Step | Estimated time |
| --- | --- |
| `sample`: 60 agent answers over DEV documents | about 1.5 h |
| labelling: each student, own sheet | 30–45 min each |
| `judge`: 60 judge calls | about 30 min |
| `kappa` | seconds |

```powershell
python -m evaluation.llm_judge sample --model $MODEL --seed 42
# -> evaluation\judge\samples_<slug>_seed42.jsonl + labels\<slug>_seed42_A.csv and _B.csv (blind: no judge verdict)
# if it stops: the same line + --resume
```

Each student labels **their own** sheet without seeing the other sheet or any judge output. Rules are in
`evaluation\judge\README.md`. The terminal tool saves after every answer, so you can stop and continue later:

```powershell
python -m evaluation.llm_judge label --sheet "evaluation\judge\labels\${SLUG}_seed42_A.csv"   # student A
python -m evaluation.llm_judge label --sheet "evaluation\judge\labels\${SLUG}_seed42_B.csv"   # student B
```

Filling the `label` column (`pass` / `fail`) in Excel also works. Save it as CSV.

```powershell
python -m evaluation.llm_judge judge --samples "evaluation\judge\samples_${SLUG}_seed42.jsonl" --judge-model $MODEL
python -m evaluation.llm_judge kappa --verdicts "evaluation\judge\verdicts_${SLUG}_seed42.json" `
  --labels "evaluation\judge\labels\${SLUG}_seed42_A.csv" "evaluation\judge\labels\${SLUG}_seed42_B.csv"
# -> results\judge_kappa_<slug>_<timestamp>.json
```

`kappa` refuses to report until both sheets are complete. `--allow-incomplete` gives a progress check, and the
output is marked incomplete. Below 0.6: write `evaluation\judge\prompt_v2.md`, sample fresh outputs with
`--seed 43`, relabel, and judge with `--prompt-version v2`.

## 6. User study (C3) and C1 manual baseline: real people, about 30–40 min per tester

Protocol: `docs\user_study.md` (5 app tasks + SUS). Baseline tasks A and B: `docs\timing_sheet.md`. Run the app
with the chosen model (`$env:LLM_MODEL = $MODEL; docker compose up -d`).

```powershell
python -m evaluation.user_study template      # creates evaluation\user_study\sessions.csv and sus.csv (never overwrites)
# fill one row per tester x task (mode app: tasks 1-5; mode manual: tasks A/B with found / false_alarms),
# and one SUS row per tester (q1..q10, 1-5). Tester codes T1, T2 ... only, no names.
python -m evaluation.user_study report --model $MODEL
# -> results\user_study_<timestamp>.json ("kind": "human") + a table to paste into docs\user_study.md
```

The report rejects names, e-mails or phone numbers in quotes, and out-of-range values. It says plainly whether the
5-tester bar is met, and never fills in missing testers.

## 7. Final held-out run, 5 runs per case (C9, Phase 5): about 3 h

Only once everything above is frozen (prompts, exemplars, judge rubric):

```powershell
python -m evaluation.run_eval --split heldout --model $MODEL --seed 42 --runs 5
# if it stops: python -m evaluation.run_eval --resume <run_id>   (printed when it stops)
```

## Commit the results (in the Phase 3 folder)

```powershell
git checkout -b phase-3-results origin/phase-3-observability
git add results evaluation\judge evaluation\user_study docs
git commit -m "Phase 3 real-model results: <model>"
git push origin phase-3-results       # then open a PR into phase-3-observability, or tell Claude to
```

Clean up when done:

```powershell
Remove-Item Env:OTEL_EXPORTER_OTLP_ENDPOINT, Env:OTEL_METRIC_EXPORT_INTERVAL -ErrorAction SilentlyContinue
cd ..; git -C <your repo folder> worktree remove ..\aidoc-phase3    # only after everything is pushed
```
