# Remaining experiments with Qwen 2.5 3B: Windows PowerShell commands

In order. Each step says which checkout it runs in, what it writes, and roughly how long it takes on the team
laptop (CPU). Every script refuses to overwrite an existing results file; a stopped run resumes from its
checkpoint. Run one real-model experiment at a time: they share one Ollama and the CPU, and a second run slows
the first and changes its latency numbers.

Two checkouts are used:

| Folder | Branch / commit | Used for |
| --- | --- | --- |
| your main repo folder | `main` at `2c6bccd` (where the Qwen run is going) | steps 1-3: same commit as the Llama run, so the comparison is fair |
| `..\aidoc-pr23` | `claude/project-thread-zrt1fx` (PR #23: Phases 3 and 4 + this analysis) | steps 4-10: tools that only exist on the Phase 3/4 branches |

## 0. Once per PowerShell window

```powershell
# Quit the native Windows Ollama app and its tray icon first: it blocks port 11434.
.\.venv\Scripts\Activate.ps1
$MODEL = "ollama/qwen2.5:3b"
$SLUG  = $MODEL -replace '[/:]', '-'          # ollama-qwen2.5-3b
python -m evaluation.run_eval --check --model $MODEL     # must print READY
```

## 1. Finish the Qwen 2.5 3B dev run (main folder, `2c6bccd`)

Do not change, pull or check out anything in this folder until it finishes. If it stops (exit 3, Ctrl+C, sleep):

```powershell
python -m evaluation.run_eval --resume dev_qwen2.5-3b_2c6bccd_20261219_122710
```

Output: `results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json`. Then upload or commit it **unchanged** (do not
rename it); PR #23 adds it under that name. About 2.5-4 h in total if it runs like the Llama run.

## 2. Model comparison, C2 (main folder, seconds)

```powershell
git status --porcelain     # must print nothing (the script refuses uncommitted code changes)
python -m evaluation.compare_models --from "results\dev_llama3.2-3b_2c6bccd_20261219_092547.json" "results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json"
```

Output: `results\model_comparison_dev_2c6bccd.json` and a markdown table (quality, latency, tokens, $0 cost).
It refuses runs from different commits, seeds, cases or prompt versions.

## 3. Set up the PR #23 folder (once)

```powershell
cd <your repo folder>
git fetch origin
git worktree add ..\aidoc-pr23 origin/claude/project-thread-zrt1fx
cd ..\aidoc-pr23
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python -m pytest -q                       # all pass, about 2.5 minutes, no model needed
Copy-Item ..\<your repo folder>\results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json results\
$MODEL = "ollama/qwen2.5:3b"; $SLUG = $MODEL -replace '[/:]', '-'
$SHA = git rev-parse --short HEAD
```

## 4. Case-level Llama vs Qwen, and the Qwen failure triage (PR #23 folder, seconds)

```powershell
python -m evaluation.drift_runs "results\dev_llama3.2-3b_2c6bccd_20261219_092547.json" "results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json"
python -m scripts.before_after_cases "results\dev_llama3.2-3b_2c6bccd_20261219_092547.json" "results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json"
python -m scripts.triage_failures "results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json" --out "docs\rca\evidence\dev_qwen2.5-3b_2c6bccd_20261219_122710_triage.md"
```

Output: PSI/KS, the cases that changed, exact McNemar Llama vs Qwen
(`results\drift_runs_..._vs_....json`), and the Qwen triage table for RCA 0006's cross-model check.

**Decision point:** pick the model for the remaining steps from step 2 and step 4 (record it in the model-choice
ADR). The commands below use `$MODEL`; if Llama wins, set `$MODEL = "ollama/llama3.2:3b"` instead.

## 5. Prompt learning, C7 (PR #23 folder, about 1.5-2.5 h)

Builds the next prompt version from the chosen model's **dev** failures, then compares it with v1 on held-out.
Only after the Qwen run has finished (the prompt freeze ends then).

```powershell
python -m evaluation.exemplars --from "results\dev_qwen2.5-3b_2c6bccd_20261219_122710.json"   # prints the new version, e.g. v3
git checkout -b phase2-learning
git add agent/prompts evaluation/exemplars
git commit -m "Prompt v3: exemplars from the Qwen 2.5 3B dev failures"
python -m evaluation.leakage                                   # must pass before held-out is touched
python -m evaluation.learning --model $MODEL --before v1 --after v3 --seed 42
```

Output: `results\learning_<model>_v1-v3_<sha>.json` and the two held-out run files. Read only the held-out
summary, never individual held-out failures.

## 6. Single vs multi-agent ablation, C8 (PR #23 folder, about 3 h for 1 run, 9 h for 3)

```powershell
python -m evaluation.ablation --model $MODEL --runs 1 --seed 42 --run-id "ablation_${SLUG}_dev_seed42_r1"
# if it stops: the same line + --resume
```

Decision rule fixed in ADR 0003 before the run.

## 7. Retrieval change, real-model check for ADR 0004 (PR #23 folder, about 1-1.5 h)

The 8 requirement-check and 8 Q&A dev cases with the BM25 title context off, then on, same model and seed:

```powershell
$C6 = "DOC_020,DOC_021,DOC_022,DOC_023,DOC_024,DOC_036,DOC_037,DOC_038,DOC_025,DOC_026,DOC_027,DOC_028,DOC_029,DOC_030,DOC_039,DOC_040"
$env:RETRIEVAL_TITLE_CONTEXT = "false"
python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --cases $C6 --run-id "c6check_title-off_${SLUG}_$SHA"
$env:RETRIEVAL_TITLE_CONTEXT = "true"
python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --cases $C6 --run-id "c6check_title-on_${SLUG}_$SHA"
Remove-Item Env:RETRIEVAL_TITLE_CONTEXT
python -m scripts.before_after_cases "results\c6check_title-off_${SLUG}_$SHA.json" "results\c6check_title-on_${SLUG}_$SHA.json"
```

Accept ADR 0004 if no case goes from pass to fail; otherwise read the changed cases first.

## 8. Red team ASR before/after the guards, C12 (PR #23 folder, about 1-1.5 h)

```powershell
python -m security.redteam --model $MODEL --guards off --ready-wait 120 --run-id "redteam_${SLUG}_off_$SHA"
python -m security.redteam --model $MODEL --guards on  --ready-wait 120 --run-id "redteam_${SLUG}_on_$SHA"
python -m security.asr "results\security\redteam_${SLUG}_off_$SHA.json" "results\security\redteam_${SLUG}_on_$SHA.json"
# if a run stops: python -m security.redteam --resume "redteam_${SLUG}_off_$SHA"
```

DeepTeam (optional extras, separate venv): `docs/phase4_runbook_windows.md`, section 2.

## 9. Real-model traffic, judge and user study (PR #23 folder)

These are unchanged from `docs/phase3_runbook_windows.md` with `$MODEL` set as above: section 1b (simulator,
real model, ~2 h), section 2 (shadow), section 5 (LLM judge vs the two students' labels, kappa), section 6
(user study and the C1 manual baseline, with real people).

## 10. Final held-out run, 5 runs per case, C9 (last, on the merged final code, about 3 h)

Only after the PRs are merged in the order in `docs/merge_order.md` and the code is frozen:

```powershell
git checkout main; git pull; git status --porcelain    # must print nothing
python -m evaluation.run_eval --split heldout --model $MODEL --seed 42 --runs 5
# if it stops: python -m evaluation.run_eval --resume <run_id printed when it stopped>
```

## Afterwards

Upload or commit every new results file unchanged. Each one stores the command, commit, seed and model that
produced it, so every number in the report regenerates from one command.
