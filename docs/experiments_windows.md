# Remaining Phase 2 experiments: Windows PowerShell commands

Run from the repository root in PowerShell, on a clean checkout of `main`. Each experiment writes new files under
`results/` and never overwrites an earlier one: a file that already exists is refused (pass `--overwrite` only on
purpose). Long runs save a checkpoint after every case. If a run stops (exit 3) or you press Ctrl+C (exit 130),
resume it with `python -m evaluation.run_eval --resume <run_id>`. The run id is printed when the run stops.

Timing guide: the Llama 3.2 3B smoke test took about 100 s per case (median), so one 40-case dev pass is about
70 minutes per model on the same laptop, and `--runs 5` is about 5 to 6 hours per model.

## 0. Once per session

```powershell
git checkout main
git pull
git status --porcelain            # must print nothing: fair comparisons refuse uncommitted code changes
python -m venv .venv              # first time only
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# Quit the native Windows Ollama app (and its tray icon) first: it blocks port 11434.
docker compose up -d ollama ollama-pull     # pulls qwen2.5:3b and llama3.2:3b if missing
docker compose exec ollama ollama list

python -m evaluation.run_eval --check --model ollama/llama3.2:3b     # must print READY
python -m evaluation.run_eval --check --model ollama/qwen2.5:3b      # must print READY
$SHA = git rev-parse --short HEAD
```

`LLM_API_BASE` is set to `http://localhost:11434` automatically for `ollama/...` models.
Optional bounds: `$env:LLM_MAX_TOKENS = "1024"`, `$env:LLM_NUM_CTX = "8192"`, `$env:LLM_TIMEOUT_S = "60"`.
Use the same values for both models, because they are recorded in each results file.

## 1. Full Llama 3.2 3B evaluation (40 dev cases)

```powershell
python -m evaluation.run_eval --split dev --model ollama/llama3.2:3b --seed 42 --run-id "dev_llama3.2-3b_$SHA"
# if it stops:  python -m evaluation.run_eval --resume "dev_llama3.2-3b_$SHA"
```

Output: `results\dev_llama3.2-3b_<sha>.json`. The printed `outcome` line splits failures into wrong answers,
infrastructure failures and agent errors. Infrastructure failures still count in `pass_rate`.

## 2. Full Qwen 2.5 3B evaluation (same commit, same cases)

```powershell
python -m evaluation.run_eval --split dev --model ollama/qwen2.5:3b --seed 42 --run-id "dev_qwen2.5-3b_$SHA"
# if it stops:  python -m evaluation.run_eval --resume "dev_qwen2.5-3b_$SHA"
```

## 3. Fair model comparison (C2)

Both runs must come from the same commit, with no uncommitted changes, the same cases, seed and prompt version.
The script refuses anything else.

```powershell
python -m evaluation.compare_models --from "results\dev_llama3.2-3b_$SHA.json" "results\dev_qwen2.5-3b_$SHA.json"
```

Output: `results\model_comparison_dev_<sha>.json` and a markdown table. Alternatively, one command runs both
models and continues their checkpoints if interrupted:
`python -m evaluation.compare_models --models "ollama/llama3.2:3b,ollama/qwen2.5:3b" --seed 42`.

## 4. C6 retrieval evaluation (recall@k with a real embedding model)

```powershell
docker compose exec ollama ollama pull nomic-embed-text
python -m evaluation.recall_at_k --embed ollama/nomic-embed-text
```

Output: `results\recall_at_k_ollama-nomic-embed-text.json`. The committed offline numbers in
`results\recall_at_k.json` stay as they are.

## 5. C7 prompt-learning experiment (held-out before/after)

Build the next prompt version from the DEV failures of the chosen model. It creates `agent/prompts/v3`, because
v1 and v2 already have results that depend on them. Then compare v1 with v3 on held-out:

```powershell
$MODEL = "ollama/llama3.2:3b"        # or the model chosen in step 3
python -m evaluation.exemplars --from "results\dev_llama3.2-3b_$SHA.json"     # dev results only; prints the new version
git checkout -b phase2-results
git add agent/prompts/v3 evaluation/exemplars/v3.json
git commit -m "Prompt v3: exemplars from the Llama 3.2 3B dev failures"
python -m evaluation.leakage                                                # must pass before held-out is run
python -m evaluation.learning --model $MODEL --before v1 --after v3 --seed 42
```

Output: `results\learning_<model>_v1-v3_<sha>.json` plus the two held-out run files. Look only at the held-out
summary, never at individual held-out failures.

## 6. Leakage verification

```powershell
python -m evaluation.leakage                 # exit 0 = no held-out text in prompts or exemplars
pytest -q tests/test_leakage.py
```

## 7. CI regression demonstration

A deliberately broken tool makes the CI eval gate fail against `results\baseline.json`, then passes again:

```powershell
$env:FAULT_EXTRACT = "error"
python -m evaluation.run_eval --split dev --model fake --quiet --out "$env:TEMP\aidoc_regression" --gate results\baseline.json
echo "exit code: $LASTEXITCODE"              # 1 = GATE FAILED (task_success 0.25 vs baseline 0.80)
Remove-Item Env:FAULT_EXTRACT
python -m evaluation.leakage
python -m evaluation.run_eval --split dev --model fake --quiet --out "$env:TEMP\aidoc_regression" --gate results\baseline.json
echo "exit code: $LASTEXITCODE"              # 0 = gate passes
```

On GitHub, the same check is the `eval-gate` job, which runs on every pull request.

## 8. Unseen-case evaluation (B8)

```powershell
python -m evaluation.new_case --scenario invoice_comparison --defects quantity_mismatch --seed 777
python -m evaluation.run_case evaluation\dataset\unseen\U777\case.json --model ollama/llama3.2:3b
```

The second command prints expected against actual results and PASS or FAIL, and saves
`results\unseen_UNSEEN_777_<model>_<time>.json`. Use another `--seed` for each new case.

## Afterwards

Commit the new results files on the `phase2-results` branch and open a pull request. Every number in the
report then traces back to a committed file and to the command stored inside it.
