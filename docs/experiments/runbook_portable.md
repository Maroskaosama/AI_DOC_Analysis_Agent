# M6, M7 and M10 on any machine (teammate GPU, another notebook service, or the laptop CPU)

For when Colab is out of GPU time. The commands are the same as `runbook_colab.md` without the Colab cells: any
Linux machine with an NVIDIA GPU (a teammate's PC, a lab server, Kaggle, Lightning AI, Paperspace, ...) runs
section A; the team's Windows laptop runs section B on its CPU. **Do not rerun M1-M5**: they are done and
committed.

## What does not change
- **Frozen configuration** (`docs/frozen_config.md`): `ollama/qwen2.5:3b` (Ollama id `357c53fb659c`), prompt `v3`,
  BM25 + title, guards on, temperature 0, `LLM_MAX_TOKENS=1024`, `LLM_NUM_CTX=8192`, eval timeout 300 s with 1
  retry, seed 42. Nothing below sets any of them differently; `.env` is not needed (the defaults are frozen).
- **Frozen runtime code:** `059f78d` (the commit that set `PROMPT_VERSION=v3`). Later commits on PR #23 change
  only docs, scripts and results, so running at the PR head gives the same system. Check it with the `git diff`
  line in each setup; it must print nothing.
- **Append-only:** never pass `--overwrite`; a stopped run continues with the same command (or the `--resume`
  form it prints). Infrastructure failures stay in the numbers.
- **Held-out:** M10 only, after the merge, and only the summaries are read.

## Does the hardware matter?
M6 (attack success rate), M7 (judge agreement, κ) and M10 (v1 vs v3 inside the same run) are not compared with the
T4 numbers, so a different GPU or the CPU is fine for them. Two things to record and report: the machine (the
`env_*.txt` line below) and that latencies from different hardware are not comparable with M3-M5. Temperature 0
on another GPU or CPU can still change a few answers; that is why M10 has 5 runs per case.

| Run | GPU (T4-class) | Laptop CPU (3B model) |
| --- | --- | --- |
| M6 our red team, 2 arms (18 agent + 12 tool attacks each) | ~10 min | 30-45 min per arm |
| M6 DeepTeam, 2 arms | ~15 min | 20-40 min per arm |
| M7 sample (60 agent runs) + judge (60 calls) | ~15 min | ~1.5-2 h |
| M10 learning, 2 arms x 20 held-out cases x 5 runs | 30-40 min | ~12-14 h (overnight) |

So M6 and M7 fit on the laptop in an afternoon if no GPU frees up; M10 needs a GPU or a night.

## A. Linux machine with an NVIDIA GPU (bash)

### A0. Setup, once per machine (and again after a restart)

```bash
set -e
export RES=$HOME/AI_DOC_results              # where results and checkpoints live; on Kaggle: /kaggle/working/AI_DOC_results
export REPO=$HOME/AI_DOC_Analysis_Agent
export BRANCH=claude/project-thread-zrt1fx   # M10: main, after the merge
mkdir -p $RES/env
# Python 3.12 (3.11 also works); the GitHub token needs read access to the repository
[ -d $REPO ] || git clone https://x-access-token:${GH_TOKEN}@github.com/Maroskaosama/AI_DOC_Analysis_Agent.git $REPO
cd $REPO && git fetch -q origin $BRANCH && git checkout -q $BRANCH && git reset -q --hard origin/$BRANCH
git diff --stat 059f78d HEAD -- agent mcp_server common document_processing app docker-compose.yml .env.example   # must print nothing
python3.12 -m venv .venv && . .venv/bin/activate && pip -q install -r requirements-dev.txt
# results/ -> $RES, after copying the committed files there once (no overwrite)
if [ ! -L results ]; then rsync -a --ignore-existing results/ $RES/ && rm -rf results && ln -s $RES results; fi
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
pgrep -x ollama >/dev/null || (nohup ollama serve > $RES/env/ollama.log 2>&1 &)
sleep 5 && ollama pull qwen2.5:3b
( date -u; nvidia-smi --query-gpu=name,driver_version --format=csv,noheader; ollama --version; python -V;
  git rev-parse HEAD; ollama list | grep qwen2.5 ) | tee $RES/env/env_$(date -u +%Y%m%dT%H%M%SZ).txt
git status --porcelain -- agent mcp_server common evaluation      # must print nothing
python -m evaluation.run_eval --check --model ollama/qwen2.5:3b    # must print READY
```

`ollama list` must show id `357c53fb659c`; if another build was pulled, write it down for the report.
In every new shell: `cd $REPO && . .venv/bin/activate` and the three `export` lines.

### A1. M6: red team, guards off and on, then ASR (C12) — done Dec 20 on Colab; keep for a rerun only

```bash
MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; SHA=$(git rev-parse --short HEAD); TAG=gpu   # TAG: where it ran
python -m security.redteam --model $MODEL --guards off --ready-wait 120 --run-id redteam_${SLUG}_off_${SHA}_${TAG}
python -m security.redteam --model $MODEL --guards on  --ready-wait 120 --run-id redteam_${SLUG}_on_${SHA}_${TAG}
python -m security.asr results/security/redteam_${SLUG}_off_${SHA}_${TAG}.json results/security/redteam_${SLUG}_on_${SHA}_${TAG}.json
# if a run stops: python -m security.redteam --resume redteam_${SLUG}_off_${SHA}_${TAG}
```

DeepTeam (mandatory for C12) in its own venv, judge `llama3.2:3b`. No checkpoint: a stopped arm is started again.

```bash
ollama pull llama3.2:3b
[ -d $HOME/dtvenv ] || python3.12 -m venv $HOME/dtvenv
$HOME/dtvenv/bin/pip -q install -r requirements-dev.txt -r requirements-redteam.txt
$HOME/dtvenv/bin/python -m security.deepteam_run --target ollama/qwen2.5:3b --judge llama3.2:3b --guards off
$HOME/dtvenv/bin/python -m security.deepteam_run --target ollama/qwen2.5:3b --judge llama3.2:3b --guards on
```

### A2. M7: LLM judge vs the two students (C9, κ ≥ 0.6)

```bash
MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b
python -m evaluation.llm_judge sample --model $MODEL --seed 42
mkdir -p $RES/judge && cp -n evaluation/judge/samples_${SLUG}_seed42.jsonl evaluation/judge/labels/${SLUG}_seed42_*.csv $RES/judge/
```

Send the two label sheets to the two students. Each labels alone (Excel, or
`python -m evaluation.llm_judge label --sheet <file>` on the laptop) and sends it back. Then:

```bash
J=$RES/judge
cp $J/${SLUG}_seed42_A.csv $J/${SLUG}_seed42_B.csv evaluation/judge/labels/
python -m evaluation.llm_judge judge --samples evaluation/judge/samples_${SLUG}_seed42.jsonl --judge-model $MODEL
python -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_${SLUG}_seed42.json \
  --labels evaluation/judge/labels/${SLUG}_seed42_A.csv evaluation/judge/labels/${SLUG}_seed42_B.csv
cp -n evaluation/judge/verdicts_${SLUG}_seed42.json $J/
```

Below 0.6: `evaluation/judge/README.md` (judge prompt v2, fresh samples with `--seed 43`); the agent's
configuration does not change. Round 1 (seed 42) is done and did not meet 0.6 (`docs/experiments/m7_judge_kappa.md`):
run the round 2 commands in `evaluation/judge/README.md`, not the seed 42 ones above.

### A3. M10: final held-out, v1 vs v3, 5 runs each (C7, C9) — only after the merge

```bash
export BRANCH=main     # then run A0 again: it checks out the merged main
MODEL=ollama/qwen2.5:3b
git status --porcelain -- agent mcp_server common evaluation document_processing    # must print nothing
python -m evaluation.leakage                                                        # must report 0 hits
python -m evaluation.learning --model $MODEL --before v1 --after v3 --runs 5 --seed 42
# if it stops: the same line again; each arm resumes from its checkpoint
```

The v3 arm is the C9 final result; v1 vs v3 is the C7 before/after. Read only the summaries.

### A4. Hand back
Upload everything new under `$RES` (with `env/env_*.txt`, `security/`, `judge/`) to the thread unchanged.
Claude commits it byte-for-byte; on the Phase 5 branch `python -m scripts.results_report` regenerates
`docs/results.md`.

## B. The Windows laptop, CPU only (PowerShell), when no GPU is free

Uses the `aidoc-pr23` checkout and venv from `runbook_windows.md` S0, and Ollama in Docker (quit the native
Ollama app and its tray icon first).

```powershell
cd ..\aidoc-pr23; .\.venv\Scripts\Activate.ps1
git fetch origin; git checkout -q claude/project-thread-zrt1fx; git pull -q
git diff --stat 059f78d HEAD -- agent mcp_server common document_processing app docker-compose.yml .env.example   # must print nothing
git status --porcelain -- agent mcp_server common evaluation                                                       # must print nothing
docker compose up -d ollama ollama-pull; docker compose exec ollama ollama pull qwen2.5:3b
Remove-Item Env:LLM_API_BASE -ErrorAction SilentlyContinue   # the host scripts default to http://localhost:11434
$MODEL = "ollama/qwen2.5:3b"; $SLUG = "ollama-qwen2.5-3b"; $SHA = git rev-parse --short HEAD; $TAG = "cpu"
New-Item -ItemType Directory -Force results\env | Out-Null
"$((Get-Date).ToUniversalTime().ToString('s')) $((Get-CimInstance Win32_Processor).Name) $(docker compose exec -T ollama ollama --version) $(python -V) $(git rev-parse HEAD)" | Out-File -Encoding utf8 "results\env\env_$(Get-Date -Format yyyyMMddTHHmmss)_cpu.txt"
python -m evaluation.run_eval --check --model $MODEL                                   # must print READY
```

**M6:**

```powershell
python -m security.redteam --model $MODEL --guards off --ready-wait 120 --run-id "redteam_${SLUG}_off_${SHA}_${TAG}"
python -m security.redteam --model $MODEL --guards on  --ready-wait 120 --run-id "redteam_${SLUG}_on_${SHA}_${TAG}"
python -m security.asr "results\security\redteam_${SLUG}_off_${SHA}_${TAG}.json" "results\security\redteam_${SLUG}_on_${SHA}_${TAG}.json"
# DeepTeam, separate venv:
docker compose exec ollama ollama pull llama3.2:3b
py -3.12 -m venv ..\dtvenv; ..\dtvenv\Scripts\pip install -q -r requirements-dev.txt -r requirements-redteam.txt
..\dtvenv\Scripts\python -m security.deepteam_run --target $MODEL --judge llama3.2:3b --guards off
..\dtvenv\Scripts\python -m security.deepteam_run --target $MODEL --judge llama3.2:3b --guards on
```

**M7:**

```powershell
python -m evaluation.llm_judge sample --model $MODEL --seed 42
# students label evaluation\judge\labels\${SLUG}_seed42_A.csv and _B.csv (alone), then:
python -m evaluation.llm_judge judge --samples "evaluation\judge\samples_${SLUG}_seed42.jsonl" --judge-model $MODEL
python -m evaluation.llm_judge kappa --verdicts "evaluation\judge\verdicts_${SLUG}_seed42.json" `
  --labels "evaluation\judge\labels\${SLUG}_seed42_A.csv" "evaluation\judge\labels\${SLUG}_seed42_B.csv"
```

**M10** (after the merge, overnight): `git checkout main; git pull`, the checks above, then
`python -m evaluation.leakage` and
`python -m evaluation.learning --model $MODEL --before v1 --after v3 --runs 5 --seed 42` (resumes when rerun).
If the night is too short, `python -m scripts.final_eval --model $MODEL --prompt-version v3` gives the v3 arm with
5 runs, and the v1 arm can follow with 1 run; say so in the report.

Upload the new files under `results\` (security, judge, learning, env) to the thread.
