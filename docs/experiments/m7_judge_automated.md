# M7 (C9): LLM judge, automated part — human labelling pending

> **Labellers: do not read this page, the verdicts file or `results/judge_automated_*.json` until both label
> sheets are finished.** Labelling is blind: the sheets have no judge verdict in them, and knowing how the judge
> graded would bias the labels and so the kappa.

Status (Dec 20): samples and judge verdicts verified and committed unchanged; **no kappa is reported yet**. The C9
number is the judge's Cohen's kappa against each of the two students' independent labels (target ≥ 0.6), computed
by `python -m evaluation.llm_judge kappa` once both sheets are complete.

## Files (committed byte-for-byte)

| File | sha256 (first 12) | What |
| --- | --- | --- |
| `evaluation/judge/samples_ollama-qwen2.5-3b_seed42.jsonl` | `b6c2b9160150` | 60 Q&A answers by the frozen agent (Qwen 2.5 3B, prompt v3) on DEV documents |
| `evaluation/judge/verdicts_ollama-qwen2.5-3b_seed42.json` | `92fac9a65eab` | the LLM judge's verdict per answer (judge `ollama/qwen2.5:3b`, rubric `prompt_v1.md`) |
| `evaluation/judge/labels/ollama-qwen2.5-3b_seed42_A.csv`, `_B.csv` | — | blank sheets, on the team's Drive; to be committed when labelled |

Made on Colab T4 at `843a321` (runtime identical to the frozen `059f78d`) at 07:38-07:39 UTC, Dec 20.

## Verified (`python -m scripts.m7_judge_analysis <samples> <verdicts>` → `results/judge_automated_ollama-qwen2.5-3b_seed42.json`)

- **Provenance:** the 60 questions, references and ids equal `build_questions(60, seed=42)` over the DEV documents
  (54 answerable, 6 unanswerable); no held-out document, nothing hand-picked.
- **Samples:** 60 answers, 54 "answered" and 6 "not found", 0 infrastructure failures, one answer model.
- **Verdicts file:** one verdict per sample, 0 parse errors, pass rate 0.85 recomputed (51 / 60), mean 477
  judge tokens per item.

## Automated analysis (for after the labelling)

Two deterministic references, neither of them the human kappa:

| Reference | Pass rate | LLM judge agreement |
| --- | ---: | ---: |
| Rubric as code (`rule_judge`, the same rubric as `prompt_v1.md`, on the evidence the judge saw) | 0.933 | 0.883 (κ 0.41) |
| Full cited page (answer gives the reference value, and the value is on the page the answer cites) | 1.000 | 0.850 |

- **The agent:** all 54 answerable questions are answered with the reference value, and the value is on the cited
  page; all 6 unanswerable ones are answered "not found". So the frozen agent's Q&A on this sample is 60/60 by the
  deterministic check; the 85% is the judge's grade, not the agent's accuracy.
- **Where the judge differs (9 items, all judge "fail" on answers the page check passes):**
  - 6 unanswerable items where the agent said "not found": the rubric says this is a pass; the judge failed all 6
    (its reasons say the answer "does not provide" the value or "does not match the evidence"). This is the judge
    not following rule 1 of its own rubric.
  - 3 answerable items (J041, J046, J059) where the value is correct and on the cited page but beyond the first
    300 characters of the cited chunk, which is all the samples keep (`graph.report` cuts citation text to 300
    characters; 38 of 54 evidence texts are at that limit). Given only what it saw, the judge's "not supported" is
    consistent with the rubric; the rubric-as-code agrees.
  - One more item (J047) is the opposite case: the value is beyond the 300 characters, the rubric-as-code fails
    it, the judge passed it.
- **Expectation, not a result:** the label sheets show the same 300-character evidence and "(no answer)" for the 6
  not-found items, so labellers who follow the rubric will likely pass those 6, and the judge-vs-human kappa may
  then fall below 0.6. That is for the kappa run to show.

## If kappa < 0.6 (the rule fixed in `evaluation/judge/README.md`)
Do not tune on these 60 items. Write `prompt_v2.md` (for example: state the not-found rule first and give "the
assistant said it was not found" its own line), sample **fresh** answers with `--seed 43`, label them again, and
rerun. A separate, honest fix for the evidence clip (store the full cited chunk in the samples) is an evaluation
change for that new round, not for this one; the agent's configuration does not change either way.

## Limitations
- The judge is the same 3B model as the answerer (self-grading), local and small; its rubric compliance is the
  weak point seen above.
- 60 items, one seed, DEV documents only; Q&A answers only (findings and extractions are scored exactly by
  `evaluation/scoring.py`, no judge).
- Labels from two students on one sheet each; no adjudication round is planned beyond the consensus pair in the
  kappa report.

## Next (team)
1. Each student labels their own sheet alone (`python -m evaluation.llm_judge label --sheet ...` or Excel).
2. Send both completed CSVs; they are committed unchanged, then:
   `python -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed42.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed42_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed42_B.csv`
