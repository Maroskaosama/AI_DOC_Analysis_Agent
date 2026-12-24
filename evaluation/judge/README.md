# LLM judge vs human labels (C9: kappa >= 0.6)

**Status Dec 21:** executed, **target not met.** Round 1 (seed 42, rubric v1): κ 0.00, degenerate (both sheets all
pass). Round 2 attempt 1 (seed 43 mixed, rubric v2): rejected by the acceptance check (0/20 known-wrong failed).
Round 2 attempt r2c: both sheets accepted (20/20 and 19/20), judge κ **0.4753** vs A, **0.4490** vs B, 0.4673 vs
consensus; A vs B 0.963. All files committed unchanged; r2c labeller provenance (Maroska and Marcillino, separately, no AI; confirmed by Maro on Dec 21, no written procedure notes received) and details in
`docs/experiments/m7_judge_kappa.md`, section 5c. The analysis was saved as
`results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2_r2c_final.json` (the command below names the file
without `_final`; the content is the same command's output).

The judge grades **free-text QA answers only** (findings and extractions are scored exactly by
`evaluation/scoring.py`). Rubric: [`prompt_v1.md`](prompt_v1.md). Code: `evaluation/llm_judge.py`.

**Follow-up study (separate; Dec 22 κ 0.8936 with label provenance not confirmed; Dec 24 retrospective evaluation κ 0.8936, labels collected after the judge ran, `evaluation/judge_retrospective.py`):** `evaluation/judge_followup.py` with `followup/`; protocol and commands in
`docs/experiments/m7_followup_protocol.md`. It does not replace the results above.

## Steps (after the Phase 2 model choice)

```bash
make judge-sample MODEL=ollama/qwen2.5:3b          # 60 answers to questions over DEV documents (54 answerable, 6 not)
#  -> evaluation/judge/samples_ollama-qwen2.5-3b_seed42.jsonl
#  -> evaluation/judge/labels/ollama-qwen2.5-3b_seed42_A.csv and _B.csv   (blind: no judge verdict inside)
```

1. **Each student labels their own sheet alone** (A and B), without looking at the other sheet or at any judge
   output. Either use the terminal tool, which shows one item at a time and saves after every answer (stop and
   continue any time): `make judge-label MODEL=... WHO=A` (or
   `python -m evaluation.llm_judge label --sheet evaluation/judge/labels/<tag>_A.csv`), or put `pass` / `fail` in
   the `label` column in a spreadsheet and save as CSV:
   - `pass`: the answer states the reference value (any date/number format) and that value is in the evidence
     shown; or, when the reference is `NOT IN DOCUMENT`, the answer says it was not found.
   - `fail`: anything else (wrong value, value not in the evidence, empty answer to an answerable question,
     invented value for an unanswerable one).
   - **Clarified for round 2 (same rule as `prompt_v2.md`):** each evidence excerpt is cut at 300 characters. If the
     excerpt is from the document the question names and is cut off before the value, count the answer as
     supported unless some excerpt shows a different value. "(no answer)" for a `NOT IN DOCUMENT` reference is a
     pass with no evidence needed.
   - Label by hand. Do not use an AI tool to suggest or fill labels, do not look at the other sheet, and write down
     who labelled, when, with which tool, and any question about the rule (the report needs it).
2. Run the judge and compute kappa:
   ```bash
   make judge MODEL=ollama/qwen2.5:3b JUDGE_MODEL=ollama/qwen2.5:3b
   make kappa MODEL=ollama/qwen2.5:3b JUDGE_MODEL=ollama/qwen2.5:3b   # -> results/judge_kappa_<judge model>_<timestamp>.json
   ```
   The report has judge vs A, judge vs B, A vs B and judge vs consensus (items where A and B agree). `kappa`
   refuses until both sheets are complete (`--allow-incomplete` gives a progress check marked incomplete, never a
   reportable number). Every file is append-only: `sample` refuses to replace existing samples or label sheets
   (use `--tag`), `judge` and `kappa` write new files; `sample` and `judge` checkpoint every item and continue
   with `--resume`.
3. If the lowest judge-vs-human kappa is below 0.6: write `prompt_v2.md` (tighter rubric), sample **fresh**
   outputs with another seed (`SEED=43`), relabel, rerun. Never tune the rubric on the items used to report kappa.

## Round 2 (seed 43, rubric v2, with known-wrong answers) — the exact commands

Team decision (Dec 20): round 1 had no human "fail", so kappa could not measure the judge. Round 2 replaces 20 of
the 60 fresh answers, chosen with seed 43, by a wrong value (`perturb`): an answerable item gets the same field's
value from another DEV document, in the original answer's format; an unanswerable item gets a fabricated value.
Evidence stays as cited. The sheets and the judge cannot tell which answers were replaced; the samples file
records it (`perturbed`, `original_answer`) for the analysis. The 20 replaced answers are wrong by construction,
so every rater should fail them; the kappa is over all 60.

Same commands in bash and PowerShell, from the repo root with Ollama serving `qwen2.5:3b` (append-only: each
refuses to replace an existing file):

```bash
python -m evaluation.llm_judge sample --model ollama/qwen2.5:3b --seed 43 --no-sheets
#  -> evaluation/judge/samples_ollama-qwen2.5-3b_seed43.jsonl (the agent's own answers, kept unchanged)
python -m evaluation.llm_judge perturb --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43.jsonl --n 20 --seed 43
#  -> evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl and labels/ollama-qwen2.5-3b_seed43_mixed_A.csv, _B.csv
#  two people label one sheet each, separately, by hand (do not open the samples files):
python -m evaluation.llm_judge label --sheet evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_A.csv
python -m evaluation.llm_judge label --sheet evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_B.csv
python -m evaluation.llm_judge judge --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --judge-model ollama/qwen2.5:3b --prompt-version v2
#  -> evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json
python -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_B.csv
python -m scripts.m7_kappa_analysis --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_B.csv --out results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2.json
```

**Round 2 attempt 1 (Dec 20) was rejected** (files verified and committed): both sheets are all pass and byte-identical, so they fail all
20 known-wrong answers (`docs/experiments/m7_judge_kappa.md`, section 5b). For the fresh attempt on the same mixed
samples, make new blank sheets and label those (the rejected ones are kept unchanged):

```bash
python -m evaluation.llm_judge sheets --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --attempt r2c
python -m evaluation.llm_judge label --sheet evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv
python -m evaluation.llm_judge label --sheet evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv
python -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv
python -m scripts.m7_kappa_analysis --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv --page-reference --out results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2_r2c.json
```

Acceptance check, fixed before labelling: a sheet counts only if it fails at least 18 of the 20 known-wrong answers. Run the analysis
(last line above) first and read `status` and `acceptance_check`; run `kappa` only if both sheets are accepted,
because `kappa` itself does not apply the check.

Send the two seed 43 samples files, both filled sheets, the verdicts and a short note on the labelling (who, when,
tool, separately or not, any AI use, any rule questions). Never run `prompt_v2` on the seed 42 samples: v2 was
written after seeing round 1, so it is reported only on fresh items. The analysis file adds how many of the 20
known-wrong answers each rater failed.

## Offline pipeline check

`--model fake` / `JUDGE_MODEL=fake` runs the same three steps with the deterministic stand-ins (the fake judge is
the rubric written as code). The tests use it with synthetic labels in a temp folder. **A fake-model kappa is never
a reportable result**; that is why no fake samples or label sheets are committed here.

Questions come only from `evaluation/dataset/dev/`; held-out documents never reach the judge set.
