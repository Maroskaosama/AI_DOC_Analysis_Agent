# LLM judge vs human labels (C9: kappa >= 0.6)

**Status Dec 20:** samples and verdicts for `ollama-qwen2.5-3b_seed42` committed and verified; the two label
sheets are being filled; no kappa yet. Labellers: do not open the verdicts file or
`docs/experiments/m7_judge_automated.md` before both sheets are done.

The judge grades **free-text QA answers only** (findings and extractions are scored exactly by
`evaluation/scoring.py`). Rubric: [`prompt_v1.md`](prompt_v1.md). Code: `evaluation/llm_judge.py`.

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

Commit the samples, both label sheets, the verdicts and the kappa report: the number must regenerate from them.

## Offline pipeline check

`--model fake` / `JUDGE_MODEL=fake` runs the same three steps with the deterministic stand-ins (the fake judge is
the rubric written as code). The tests use it with synthetic labels in a temp folder. **A fake-model kappa is never
a reportable result**; that is why no fake samples or label sheets are committed here.

Questions come only from `evaluation/dataset/dev/`; held-out documents never reach the judge set.
