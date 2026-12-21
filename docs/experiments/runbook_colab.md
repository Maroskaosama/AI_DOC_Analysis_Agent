# Remaining experiments on Google Colab (M4-M10), with Drive checkpoints

> No Colab GPU left? The same runs on any NVIDIA machine or the laptop CPU: [`runbook_portable.md`](runbook_portable.md).

Replaces the PowerShell commands of `runbook_windows.md` for every **model run** from M4 on. M8 (user study, the
app in `docker compose`) and M9 (simulator into Grafana, fake model) need Docker, which Colab does not have: they
stay on the laptop, commands in `runbook_windows.md`.

**Done, do not rerun:** M1-M2 (Qwen and comparison files, paired test), **M3** (Colab T4, `2daba53`, 92.5%,
`results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`; ADR 0004 and ADR 0005 accepted on it, RCA 0008),
and prompt v3 (built from the M3 dev failures with `python -m evaluation.exemplars --from
results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`; deterministic, committed to PR #23).

**Rules.** Every model run from here on uses the same Colab T4 setup as M3, so runs compare like with like
(never compare latency with the CPU laptop runs). One model job at a time. Every script refuses to overwrite a
results file and resumes from its checkpoint; never pass `--overwrite`. All results and checkpoints live on
Google Drive (`MyDrive/AI_DOC_results`), so a disconnected runtime loses nothing: run the setup cell again, then the same command (or the
`--resume` form it printed).

## C0. Setup cell (run at the start of every Colab session)

For the existing setup: Python 3.12 runtime with the requirements already installed, the repository clone used
for M3, and the Drive folder `MyDrive/AI_DOC_results` that M3 wrote to (`--out /content/drive/MyDrive/AI_DOC_results`).
Colab secret `GH_TOKEN` (read access) for `git fetch`.

```python
from google.colab import drive, userdata
drive.mount('/content/drive')
import os
os.environ['GH_TOKEN'] = userdata.get('GH_TOKEN')
```

```bash
%%bash
set -e
REPO=/content/AI_DOC_Analysis_Agent                  # your existing clone; adjust if it lives elsewhere
RES=/content/drive/MyDrive/AI_DOC_results            # the Drive folder M3 wrote to
BRANCH=claude/project-thread-zrt1fx                  # M10, after the merge: main at the freeze tag
mkdir -p $RES/env
[ -d $REPO ] || git clone -q https://x-access-token:${GH_TOKEN}@github.com/Maroskaosama/AI_DOC_Analysis_Agent.git $REPO
cd $REPO && git fetch -q origin $BRANCH && git checkout -q $BRANCH && git reset -q --hard origin/$BRANCH
# Every script writes to results/ (and results/checkpoints/): make results/ point at the Drive folder, after copying
# the committed files there once without overwriting anything. The provenance check (git "dirty") looks only at
# agent/, mcp_server/, common/ and evaluation/, so the link does not mark runs as dirty.
if [ ! -L results ]; then rsync -a --ignore-existing results/ $RES/ && rm -rf results && ln -s $RES results; fi
pip -q install -r requirements-dev.txt               # no-op if already installed
pgrep -x ollama >/dev/null || (nohup ollama serve > /content/ollama.log 2>&1 &)
sleep 5 && ollama pull qwen2.5:3b
( date -u; nvidia-smi --query-gpu=name,driver_version --format=csv,noheader; ollama --version; python -V;
  git rev-parse HEAD; ollama list | grep qwen2.5 ) | tee $RES/env/env_$(date -u +%Y%m%dT%H%M%SZ).txt
git status --porcelain -- agent mcp_server common evaluation      # must print nothing
python -m evaluation.run_eval --check --model ollama/qwen2.5:3b    # must print READY
```

Check that `ollama list` shows id `357c53fb659c` as in M3; if Ollama pulled another build, note it in the report.
Each cell below starts with `cd /content/AI_DOC_Analysis_Agent`. If a session disconnects, run C0 again and then the
same cell: every step resumes from its checkpoint on Drive (or use the `--resume` form the script printed).

## D1-D2. DOC_009 diagnostics (dev only, minutes; RCA 0008)

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; SHA=$(git rev-parse --short HEAD)
python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --prompt-version v1 --cases DOC_009 --runs 5 \
  --run-id dev_${SLUG}_v1_DOC_009_r5_${SHA}_colab                                   # D1: one-off or systematic?
python -m scripts.raw_extract inv_09.pdf invoice --model $MODEL | tee results/raw_extract_inv_09_${SHA}.txt   # D2
python -m scripts.raw_extract grn_09.pdf delivery_receipt --model $MODEL | tee results/raw_extract_grn_09_${SHA}.txt
```

If D1 fails DOC_009 in 2 or more of 5 runs, the supplier fill (RCA 0008, step 3) goes in before the freeze, and
only the 24 comparison and extraction dev cases are re-run.

## M4. Prompt v3 vs v1 on dev (C7, C11), ~6 min on the T4 — done Dec 19: v3 39/40, v1 37/40, rule met, v3 frozen

v3 = v1 plus one exemplar (DOC_023) in `check_requirement.md`. v1 on dev is M3; only v3 runs.

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; SHA=$(git rev-parse --short HEAD)
M3=results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json
python -m evaluation.leakage                                      # must report 0 hits
python -m evaluation.run_eval --split dev --model $MODEL --seed 42 --prompt-version v3 \
  --run-id dev_${SLUG}_v3_title-on_${SHA}_colab
V3=results/dev_${SLUG}_v3_title-on_${SHA}_colab.json
python -m scripts.before_after_cases $M3 $V3
python -m evaluation.drift_runs $M3 $V3
# if it stops: python -m evaluation.run_eval --resume dev_${SLUG}_v3_title-on_${SHA}_colab
```

Choose v3 only if it passes at least as many dev cases as v1 (37/40) **not counting DOC_023**, the case its one
exemplar comes from, and loses nothing on S3 (0 wrongly satisfied), escalation accuracy or invented values, and
no requirement expected "satisfied" turns "not satisfied" (the exemplar's lesson, "a different number contradicts
it", is wrong for requirements such as "payment within 45 days" against a 30-day clause). Otherwise keep v1. The
dev score of v3 is optimistic by construction; M10 reports it on held-out and cannot change the choice.

## Freeze (dev data only)

Record in the plan (Step 11) and one commit on PR #23: model `qwen2.5:3b` (ADR 0005, accepted), retrieval BM25 +
title (ADR 0004, accepted), prompt `$PV` from M4, guards on, `LLM_MAX_TOKENS=1024`, `LLM_NUM_CTX=8192`, judge
prompt v1, and the D1 outcome. Send the M4 and D1 files to the thread (or upload them from Drive); Claude commits
them unchanged. The cells below use `PV=v3`; start M5 only after the freeze is recorded in
`docs/frozen_config.md` (recorded Dec 19: v3 frozen).

## M5. Single vs multi-agent ablation (C8) — done Dec 20: single agent kept (ADR 0003 accepted)

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; PV=v3   # the frozen version (docs/frozen_config.md)
python -m evaluation.ablation --model $MODEL --runs 3 --seed 42 --prompt-version $PV \
  --run-id ablation_${SLUG}_${PV}_dev_seed42_r3_colab
# if it stops: the same line + --resume
```

`--runs 3` (the optional O2 of the laptop runbook) is affordable on the T4. Decision rule fixed in ADR 0003.
After the run: `python -m scripts.ablation_analysis results/ablation_${SLUG}_${PV}_dev_seed42_r3_colab.json`.

## M6. Red team, our suite and DeepTeam, guards off and on (C12) — done Dec 20 at `843a321` (results in `results/security/`, RCA 0009)

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; SHA=$(git rev-parse --short HEAD); PV=v3
export PROMPT_VERSION=$PV
python -m security.redteam --model $MODEL --guards off --ready-wait 120 --run-id redteam_${SLUG}_off_${SHA}_colab
python -m security.redteam --model $MODEL --guards on  --ready-wait 120 --run-id redteam_${SLUG}_on_${SHA}_colab
python -m security.asr results/security/redteam_${SLUG}_off_${SHA}_colab.json results/security/redteam_${SLUG}_on_${SHA}_colab.json
# if a run stops: python -m security.redteam --resume redteam_${SLUG}_off_${SHA}_colab
```

DeepTeam in its own venv (it pins newer OpenTelemetry packages); the judge model is pulled to Drive once. No
checkpoint: a stopped arm is started again and writes a new file.

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; export PROMPT_VERSION=v3   # the frozen version
ollama pull llama3.2:3b
[ -d /content/dtvenv ] || python -m venv /content/dtvenv
/content/dtvenv/bin/pip -q install -r requirements-dev.txt -r requirements-redteam.txt
/content/dtvenv/bin/python -m security.deepteam_run --target $MODEL --judge llama3.2:3b --guards off
/content/dtvenv/bin/python -m security.deepteam_run --target $MODEL --judge llama3.2:3b --guards on
```

## M7. LLM judge vs the two students (C9, κ ≥ 0.6) — round 1 done Dec 20, κ 0.00, not met (`docs/experiments/m7_judge_kappa.md`); round 2 (rubric v2, seed 43): commands in `evaluation/judge/README.md`

Run it after M5 and M6: `sample` writes into `evaluation/judge/`, which counts as a code change for later runs.

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; export PROMPT_VERSION=v3   # the frozen version
python -m evaluation.llm_judge sample --model $MODEL --seed 42
mkdir -p /content/drive/MyDrive/AI_DOC_results/judge && cp -n evaluation/judge/samples_${SLUG}_seed42.jsonl evaluation/judge/labels/${SLUG}_seed42_*.csv /content/drive/MyDrive/AI_DOC_results/judge/
```

Each student downloads their own sheet from `MyDrive/AI_DOC_results/judge/`, labels it alone (Excel or
`python -m evaluation.llm_judge label --sheet ...` on the laptop), and uploads it back. Then:

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b; SLUG=ollama-qwen2.5-3b; J=/content/drive/MyDrive/AI_DOC_results/judge
cp $J/${SLUG}_seed42_A.csv $J/${SLUG}_seed42_B.csv evaluation/judge/labels/
python -m evaluation.llm_judge judge --samples evaluation/judge/samples_${SLUG}_seed42.jsonl --judge-model $MODEL
python -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_${SLUG}_seed42.json \
  --labels evaluation/judge/labels/${SLUG}_seed42_A.csv evaluation/judge/labels/${SLUG}_seed42_B.csv
cp -n evaluation/judge/verdicts_${SLUG}_seed42.json $J/
```

Send the judge files to the thread to be committed before the merge (M10 refuses a tree with uncommitted files
under `evaluation/`).

## M10. Final held-out run, v1 and v3, 5 runs each (C7, C9)

After your approval and the merge in `docs/merge_order.md`. In C0 set `BRANCH=main` and check out the freeze tag.
On the T4 the 200 case runs take about 30-40 minutes (M3: 40 cases in 6 min), so both arms get 5 runs.

```bash
%%bash
cd /content/AI_DOC_Analysis_Agent; MODEL=ollama/qwen2.5:3b
git status --porcelain -- agent mcp_server common evaluation document_processing    # must print nothing
python -m evaluation.leakage
python -m evaluation.learning --model $MODEL --before v1 --after v3 --runs 5 --seed 42
# if it stops: rerun the same line; each arm resumes from its checkpoint on Drive
```

The arm of the chosen prompt is the C9 final result; v1 vs v3 is the C7 before/after. Held-out numbers are
reported as they are and change no choice; read only the summaries, never individual held-out failures.
`python -m scripts.final_eval --model $MODEL --prompt-version $PV` is the single-arm alternative with the same
checks built in.

## Afterwards

Every new file is on Drive under `MyDrive/AI_DOC_results/` (plus `env/` and `judge/`). Upload them to the thread
unchanged, with the matching `env/env_*.txt`, and Claude commits them. On the Phase 5 branch, regenerate
`docs/results.md` with `python -m scripts.results_report`.
