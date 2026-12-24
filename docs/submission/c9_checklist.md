# C9 checklist: every official requirement (15 marks)

Audited Dec 24 2026 on `main` at `97f910c`. Official text, `agentic_ai_capstone_rubric.md`:

> 50+ structured cases (state, conversation, expected tool calls + params), 20% edge/adversarial, held-out split; tool recall,
> precision, and parameter accuracy; 5+ runs per case; hallucination and fuzz tests; LLM judge checked against human labels
> (kappa >= 0.6); evals in CI block regressions.

The rubric sets numbers for the case count, the edge/adversarial share, the runs per case and kappa. It sets none for tool recall,
precision, parameter accuracy or hallucination.

| # | Requirement | Status | Verified result | Evidence | Limitation |
|---|---|---|---|---|---|
| 1 | 50+ structured cases | met | 60: 40 dev, 20 held-out | `evaluation/dataset/dev/cases.jsonl`, `evaluation/dataset/heldout/cases.jsonl` | Generated documents, not real invoices |
| 2 | 20% edge or adversarial | met | 20 of 60 (33%): 12 edge, 8 adversarial | `tags` in the same files | Held-out alone: 5 of 20 (25%) |
| 3 | Separate held-out set | met | Leakage scan: 87 held-out fingerprints, 0 hits | `evaluation/dataset/heldout/`, `evaluation/leakage.py`, `tests/test_leakage.py` | 20 cases, so one case is 5 points |
| 4 | State, conversation, expected tool calls and parameters | met | All 60 cases have every field; 145 expected calls | same case files | One dev case (DOC_029) correctly expects no tool call |
| 5 | Tool recall | met (measured) | 0.825 held-out, 0.915 dev | held-out and dev files below | Under our own 0.9 target on held-out |
| 6 | Tool precision | met (measured) | 0.89 held-out, 0.978 dev | same | Just under our own 0.9 target on held-out |
| 7 | Parameter accuracy | met (measured) | 0.845 held-out, 0.919 dev | same | No target set |
| 8 | 5+ runs per case | met on held-out | 20 cases x 5 runs, for prompt v1 and for v3 (200 runs); 18 of 20 cases pass in all 5 | held-out files below | **The 40 dev cases do not have 5 runs.** One run in each dev evaluation, 3 per arm in the ablation. All 5 held-out runs gave the same pass result, as expected at temperature 0 |
| 9 | Hallucination tests | met | 7 tests pass; 0 of 15 scored held-out runs hallucinated | `tests/test_hallucination.py`, held-out files | The 15 runs are 3 questions x 5; a fourth question went to the wrong workflow and was not scored |
| 10 | Fuzz tests | met | All pass: random input to every tool, truncated, random and damaged files | `tests/test_fuzz.py` | 60 generated examples per property |
| 11 | LLM judge checked against human labels | met for the check itself | Original M7: 60 answers, two raters, recomputed from the label files | `results/judge_kappa_ollama-qwen2.5-3b_20261221T170329Z.json`, `docs/experiments/m7_judge_kappa.md` | See Kappa |
| 12 | Kappa >= 0.6 | **original: not met. Retrospective: number reached, method open to the examiner** | 0.4753 and 0.4490; retrospective 0.8936 | See Kappa | See Kappa |
| 13 | Evals in CI block regressions | **met** | The gate fails demo PR #25: task success 0.700, floor 0.75. Since Dec 24, branch protection on `main` requires all 7 checks with no admin bypass, and PR #25 is blocked from merging (GitHub `mergeable_state: blocked`). PR #25 was closed without merging | `.github/workflows/ci.yml`, `results/baseline.json`, `docs/submission/ci_regression_evidence.md`, `docs/screenshots/ci_regression/` | The gate uses the fake model, so it checks the pipeline and the deterministic business logic, not model quality. Protection was turned on after the merges of Dec 21-24, so it protects merges from Dec 24 on |

Held-out: `results/learning_heldout_ollama-qwen2.5-3b_v3_c504cc2.json` (v1 gives the same values).
Dev: `results/dev_ollama-qwen2.5-3b_v3_title-on_fc7a9f3_colab.json`.

## Kappa: three separate things

**1. What the rubric requires.** An LLM judge checked against human labels, kappa at least 0.6. It does not say when labels must be
collected, which model judges, or how many raters. It does require the labels to be human.

**2. Original M7 result (Dec 21): not met.** Qwen 2.5 3B as judge: 0.4753 against rater A, 0.4490 against rater B; the raters agree
with each other at 0.963. This stays the original result.

**3. Retrospective agreement evaluation (Dec 24).** Gemma 3 12B as judge, 80 dev items, against two label files collected about
42 hours after the judge ran: kappa 0.8936 against each rater and against the consensus, 95% interval 0.777 to 0.9745, agreement
95%, raters 100%, 4 false positives, 0 false negatives, 0 invalid outputs. **The number is above 0.6. It is not the pre-registered
result**, and our own protocol refuses labels sealed after the judge ran. The examiner decides whether the method is acceptable.

What the examiner needs to know:
- The labels came after the result was known, and both raters were replaced.
- That people made them by hand, independently and without AI is the project owner's statement and the raters' declarations. The
  files cannot prove it.
- All 80 labels equal the answer key and the two earlier pairs of label files. By an earlier account, an AI tool made the first
  pair, and the origin of its labels is not confirmed.
- One rater declares earlier M7 labelling. The other's two exports carry the same labels but a different name and a different
  answer to that question.
- 32 of the 80 answers were planted errors, which are easier to judge than natural ones. Dev documents only.

Full record: `docs/experiments/m7_followup_protocol.md`, sections 10 and 11 (PR #26).

## Our own targets, not in the rubric

Tool recall and precision of 0.9; sealing labels before the judge runs; one replacement rater at most. Missing them is reported, but
the rubric does not ask for them.

## Estimated marks

The rubric scores levels: 15, 11.25, 7.5 or 3.75. This is the team's estimate; the examiner grades.

| Examiner's view | Marks |
|---|---:|
| Accepts the retrospective kappa (branch protection is on since Dec 24) | 15 |
| **Counts kappa as not met, everything else accepted (our working estimate)** | **11.25** |
| Also objects to another item, such as dev cases without 5 runs | 7.5 |

## Mandatory work left

1. Done Dec 24: branch protection on `main` (7 required checks, no bypass), PR #25 recorded as blocked and closed unmerged.
2. Nothing else can be fixed by more runs of the kappa study.
