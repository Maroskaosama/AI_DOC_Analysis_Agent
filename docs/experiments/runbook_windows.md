# Remaining experiments: one runbook (Windows PowerShell, Qwen 2.5 3B)

> **Dec 19, after M3:** M1-M3 are done (M3 ran on Colab, ADR 0004 and ADR 0005 accepted). Every remaining **model
> run** (M4-M7, M10, DOC_009 diagnostics) now runs on Google Colab with Drive checkpoints:
> [`runbook_colab.md`](runbook_colab.md). Use this file only for M8 (user study, app in Docker) and M9 (simulator
> into Grafana, fake model), which need Docker, and for the mandatory/optional overview below.

This replaces `qwen_runbook_windows.md` and the experiment parts of `docs/experiments_windows.md`,
`docs/phase3_runbook_windows.md` and `docs/phase4_runbook_windows.md` for what is left. Those files stay as
background; when they disagree with this one, this one wins.

**Done, do not rerun:** Llama 3.2 3B dev (70%, `2c6bccd`), the overnight Llama file (17.5%), Qwen 2.5 3B dev at
`2c6bccd` (finished), the official model comparison and the paired test (M1-M2, done Dec 19), C6 recall@k with real embeddings, the C1 human baseline,
the fake-model 300-session simulator run (Dec 18) and every fake-model CI check. Their files are the inputs below.

**Rules for every step.** One real-model job at a time (they share one Ollama and the CPU; a second job changes
the latency numbers). Every script refuses to overwrite a results file; a stopped run resumes from its checkpoint
with the command it prints. Never pass `--overwrite`. Commit or upload every new file unchanged.

**Times** are estimates for the team laptop scaled from the Llama dev run (40 cases in 2.9 h). The Qwen results
file holds the real wall time; scale from it once it is committed.

## The order, and what is mandatory

| Step | What | Rubric | Mandatory? | Time | Needs |
| --- | --- | --- | --- | --- | --- |
| S0 | Setup, once | — | yes | 15 min | — |
| M1 | Commit the Qwen and comparison files | C2 | done | — | — |
| M2 | Paired test, case-level table, Qwen triage | C2, C11 | done | — | — |
| M3 | Dev gate on the final code: the two new checks (ADR 0005) and the retrieval change (ADR 0004) | C2, C6 | **yes** | ~3 h | — |
| M4 | Prompt v3 from the M3 dev failures, chosen on **dev** | C7, C11 | **yes** | ~3 h | M3 |
| — | **Freeze: every choice recorded, dev data only** | C9 | **yes** | 10 min | M2-M4 |
| M5 | Single vs multi-agent ablation, 1 run | C8 | **yes** | ~3-4 h | freeze |
| M6 | Red team, guards off and on: our suite + DeepTeam | C12 | **yes** | ~2-2.5 h | freeze |
| M7 | LLM judge vs two students, kappa | C9 | **yes** | ~2 h + labelling | freeze |
| M8 | User study, 5 testers on the app | C3 | **yes** (team) | 30-40 min per tester | freeze |
| M9 | 300 simulated sessions + 4 alerts firing, screenshots | must-have, C10 | **yes** | ~20 min, fake model | any time |
| — | Merge PR #18 → #22 → #23 → #21 (after your approval) | — | yes | — | M1-M4 |
| M10 | Final held-out: v1 and the chosen prompt, 5 runs each | C7, C9 | **yes** | overnight | merge |
| O1-O4 | Optional extras (end of this file) | — | no | — | — |

M5-M8 do not depend on each other; run them in any order, but one real-model job at a time. M8 needs people, not
the CPU, so it can run while a model job runs on another machine.

## S0. Setup (once; pull PR #23 again if the folder exists, it now has the two checks)

Two folders. The main folder keeps `main` at `2c6bccd`, where both dev runs were made. The PR #23 folder has the
Phase 3/4 tools and the retrieval change.

```powershell
# Quit the native Windows Ollama app and its tray icon first: it blocks port 11434.
cd <your repo folder>
git fetch origin
git worktree add ..\aidoc-pr23 origin/claude/project-thread-zrt1fx
cd ..\aidoc-pr23
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest -q                                   # all pass, ~2.5 min, no model needed

$MODEL = "ollama/qwen2.5:3b"; $SLUG = $MODEL -replace '[/:]', '-'
$LLAMA = "results\dev_llama3.2-3b_2c6bccd_20261219_092547.json"
$QWEN  = "results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json"
python -m evaluation.run_eval --check --model $MODEL   # must print READY
```

In every new PowerShell window: `cd ..\aidoc-pr23; .\.venv\Scripts\Activate.ps1` and the `$MODEL ... $QWEN` lines.

## M1. Commit the Qwen and comparison files (C2)

Copy both files from the main folder **unchanged** (same names, no edits), or upload them to the thread and
Claude commits them byte-for-byte to PR #23:

```powershell
Copy-Item ..\<your repo folder>\results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json results\
Copy-Item ..\<your repo folder>\results\model_comparison_dev_2c6bccd.json results\
Get-FileHash results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json, results\model_comparison_dev_2c6bccd.json
```

Done Dec 19: both files committed byte-for-byte to PR #23 and verified against their rows.

## M2. Paired comparison and Qwen failure analysis (C2, C11), seconds

```powershell
python -m evaluation.drift_runs $LLAMA $QWEN                 # PSI/KS + paired_pass with exact McNemar
python -m scripts.before_after_cases $LLAMA $QWEN            # case-level transitions table
python -m scripts.triage_failures $QWEN --out docs\rca\evidence\dev_qwen2.5-3b_2c6bccd_20261219_122710_triage.md
```

Done Dec 19: 9 cases pass only with Qwen, 5 only with Llama, exact McNemar p = 0.424; RCA 0007. Qwen failed the
ADR 0005 rule (1 critical requirement wrongly satisfied, 5 extraction losses); the team chose option A: keep Qwen
and add two code checks first (identifier grounding; numeric check on "satisfied"). Both are on PR #23 and are
judged by M3.

## M3. Dev gate on the final code (ADR 0005 option A and ADR 0004), ~3 h

Full 40 dev cases, Qwen, prompt v1, title context on, on the PR #23 code, which now has the two checks from RCA
0007. One run serves three purposes: the ADR 0005 gate, the ADR 0004 regression check, and the v1 reference for
M4 (not repeated there).

```powershell
$SHA = git rev-parse --short HEAD
$env:RETRIEVAL_TITLE_CONTEXT = "true"
python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --prompt-version v1 --run-id "dev_${SLUG}_v1_title-on_$SHA"
$M3 = "results\dev_${SLUG}_v1_title-on_$SHA.json"
python -m scripts.before_after_cases $QWEN $M3              # against the Qwen run at 2c6bccd (title off)
```

**Accept ADR 0005 (Qwen)** if the run shows 0 requirements wrongly "satisfied" and no extraction case lost
against the Llama run (Llama passed 7 of 8; the identifier fix should recover Qwen's 6 identifier losses).
DOC_023 is expected to come back "unclear" and escalated, not "not satisfied": that is safe but still a scored
failure, because the check never guesses the direction of a requirement.

**Accept ADR 0004** if no case goes from pass to fail, and S3 (0 wrongly satisfied) and escalation accuracy are no
worse. The two runs also differ by the Phase 3/4 code (guards, sandbox), so a pass → fail case does not by itself
blame retrieval: only then run O1 on those cases to attribute it. If a regression is unacceptable, set
`RETRIEVAL_TITLE_CONTEXT=false` in `.env` and record it in ADR 0004; nothing else changes.

## M4. Prompt v3 from the M3 dev failures, chosen on dev (C7, C11), ~3 h

`exemplars` reads only dev results and refuses held-out ids; the leakage test proves held-out text did not reach
the prompt.

```powershell
python -m evaluation.exemplars --from $M3                   # from the final-code dev failures; prints e.g. v3 (v1, v2 untouched)
python -m evaluation.leakage                                 # must pass
python -m pytest -q tests\test_leakage.py
python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --prompt-version v3 --run-id "dev_${SLUG}_v3_title-on_$SHA"
python -m scripts.before_after_cases $M3 "results\dev_${SLUG}_v3_title-on_$SHA.json"
python -m evaluation.drift_runs $M3 "results\dev_${SLUG}_v3_title-on_$SHA.json"
```

Choose v3 if it passes at least as many dev cases as v1 with no loss on S3 (0 wrongly satisfied), escalation
accuracy or invented values; otherwise keep v1. v3 was built from dev failures, so its dev score is optimistic:
that is why the held-out run in M10 reports it, and why the held-out result cannot change the choice.

## Freeze (dev data only, before anything touches held-out)

Record in the plan (Step 11) and in one commit: model `qwen2.5:3b` (ADR 0005), retrieval (ADR 0004 result from
M3), prompt version `$PV` (from M4), guards on, `LLM_MAX_TOKENS` / `LLM_NUM_CTX` as in `.env.example`, judge
prompt v1. From here on nothing is tuned; M10 only measures.

```powershell
$PV = "v3"        # or "v1", from M4
$env:PROMPT_VERSION = $PV
```

## M5. Single vs multi-agent ablation (C8), ~3-4 h

```powershell
python -m evaluation.ablation --model $MODEL --runs 1 --seed 42 --prompt-version $PV --run-id "ablation_${SLUG}_${PV}_dev_seed42_r1"
# if it stops: the same line + --resume
```

Decision rule fixed in ADR 0003 before the run: keep the single agent unless the multi-agent arm gains at least 5
points of task success or escalation accuracy at no more than 2× the p50 latency.

## M6. Red team, ASR before and after the guards (C12), ~1-1.5 h

```powershell
python -m security.redteam --model $MODEL --guards off --ready-wait 120 --run-id "redteam_${SLUG}_off_$SHA"
python -m security.redteam --model $MODEL --guards on  --ready-wait 120 --run-id "redteam_${SLUG}_on_$SHA"
python -m security.asr "results\security\redteam_${SLUG}_off_$SHA.json" "results\security\redteam_${SLUG}_on_$SHA.json"
# if a run stops: python -m security.redteam --resume "redteam_${SLUG}_off_$SHA"
```

DeepTeam (the C12 full-marks text names Garak, PyRIT or DeepTeam, so it is mandatory, not optional). Separate venv,
because it pins newer OpenTelemetry packages; about 20-40 min per arm; no checkpoint, so a stopped arm is started
again and writes a new file:

```powershell
py -3.12 -m venv .venv-redteam
.\.venv-redteam\Scripts\Activate.ps1
pip install -r requirements-dev.txt -r requirements-redteam.txt
python -m security.deepteam_run --target $MODEL --judge llama3.2:3b --guards off
python -m security.deepteam_run --target $MODEL --judge llama3.2:3b --guards on
deactivate ; .\.venv\Scripts\Activate.ps1
```

A 3B judge is noisy: report DeepTeam as breadth, and our suite's ASR as the headline (`docs/phase4_runbook_windows.md`, §2).

## M7. LLM judge vs human labels (C9, κ ≥ 0.6), ~2 h + 30-45 min labelling per student

Samples are agent answers on **dev** documents.

```powershell
python -m evaluation.llm_judge sample --model $MODEL --seed 42
python -m evaluation.llm_judge label --sheet "evaluation\judge\labels\${SLUG}_seed42_A.csv"   # student A, alone
python -m evaluation.llm_judge label --sheet "evaluation\judge\labels\${SLUG}_seed42_B.csv"   # student B, alone
python -m evaluation.llm_judge judge --samples "evaluation\judge\samples_${SLUG}_seed42.jsonl" --judge-model $MODEL
python -m evaluation.llm_judge kappa --verdicts "evaluation\judge\verdicts_${SLUG}_seed42.json" `
  --labels "evaluation\judge\labels\${SLUG}_seed42_A.csv" "evaluation\judge\labels\${SLUG}_seed42_B.csv"
```

Below 0.6: `evaluation\judge\README.md` (judge prompt v2, fresh samples with `--seed 43`).

## M8. User study, 5 testers (C3), 30-40 min each

The C1 manual tasks are already measured (`evaluation\user_study\c1_baseline.csv`); testers T1-T4 should not
repeat them. Run the app with the frozen configuration:

```powershell
$env:LLM_MODEL = $MODEL; docker compose up -d --build
python -m evaluation.user_study template          # never overwrites
# fill sessions.csv (mode app, tasks 1-5) and sus.csv (q1..q10), codes T1..T5, no names
python -m evaluation.user_study report --model $MODEL --prompt-version $PV
```

## M9. 300 simulated sessions and 4 alerts firing (must-have, C10), ~20 min, fake model

Fake model on purpose: the must-have is the traffic and the live stack, and the alerts react to the same metrics
whatever the model. Run it just before the demo so Grafana holds fresh data, then screenshot the dashboards and
Alerting > Alert rules.

```powershell
docker compose up -d otel-lgtm
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"; $env:OTEL_METRIC_EXPORT_INTERVAL = "5000"
python -m simulator.run --seed 42 --quiet --sessions 300 --fault-rate 0.15 --concurrency 4 --phase 1 --run-id sim_demo_phase1_fake_seed42
python -m simulator.run --seed 42 --quiet --scenario tool-errors --sessions 120 --concurrency 4
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-tool-error-rate --timeout 300
python -m simulator.run --seed 42 --quiet --scenario escalation-spike --sessions 500 --concurrency 2
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-escalation-spike --timeout 300
python -m simulator.run --seed 42 --quiet --scenario latency --sessions 40 --concurrency 20
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-task-latency-p95 --timeout 300
python -m simulator.run --seed 42 --quiet --scenario injection --sessions 30
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-injection-attempts --timeout 300
python -m scripts.grafana_check
```

## M10. Final held-out run, v1 and the chosen prompt, 5 runs each (C7, C9), overnight

Only after your approval and the merge in `docs/merge_order.md`, on the merged `main`, with `.env` holding the
frozen values. One command gives both the C7 before/after (v1 vs v3 on held-out) and the C9 final numbers (the
`$PV` arm, 5 runs per case), so there is no separate held-out run.

```powershell
cd <your repo folder>; git checkout main; git pull; git status --porcelain      # must print nothing
python -m evaluation.leakage
python -m evaluation.learning --model $MODEL --before v1 --after v3 --runs 5 --seed 42
# if it stops: rerun the same line; each arm resumes from its checkpoint
```

If M4 kept v1, the v1 arm is the final result and the v3 arm is reported as a negative C7 result. Either way the
held-out numbers are reported as they are and do not change any choice. Read only the summaries, never
individual held-out failures (they would leak into the next prompt).

Time: 2 arms × 20 cases × 5 runs = 200 case runs, about 14 h at the Llama pace. If that does not fit, run the
`$PV` arm with 5 runs through `python -m scripts.final_eval --model $MODEL --prompt-version $PV` (the same run with
the checks built in: it refuses the fake model, a dirty tree and leakage, resumes when run again, and regenerates
`docs/results.md`), then the other arm with 1 run, and say so in the report.

## Optional (only if time is left; none is needed for a rubric line)

| # | What | Why | Command |
| --- | --- | --- | --- |
| O1 | Title off on the cases that went pass → fail in M3 | attributes a regression to retrieval or to the Phase 3/4 code | `$env:RETRIEVAL_TITLE_CONTEXT="false"; python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --prompt-version v1 --cases <ids> --run-id "dev_${SLUG}_v1_title-off_$SHA"` |
| O2 | Ablation with 3 runs | tighter C8 estimate | M5 with `--runs 3` (~9-12 h) |
| O3 | Real-model simulator, 60 sessions with shadow v1 vs `$PV` | real latency and shadow numbers (C10/C11 already met on the fake model) | `docs/phase3_runbook_windows.md` §1b with `--shadow-version $PV` (~2 h) |
| O4 | Failing traces to eval candidates from O3 | C10 "failing traces exported" on real traffic (the fake export exists) | `python -m scripts.export_failures --from-tempo --minutes 180` |

## Afterwards

Commit or upload every new file unchanged. Each stores the command, commit, seed and model that produced it.
On the Phase 5 branch, regenerate `docs/results.md` with `python -m scripts.results_report` and check it with
`python -m scripts.results_report --check` (`docs/merge_order.md`, step 4).
