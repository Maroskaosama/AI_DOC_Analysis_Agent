# RCA 0008: the M3 dev gate run (Qwen 2.5 3B, commit `2daba53`, Colab T4)

| | |
| --- | --- |
| Seen in | Full 40-case dev run, `ollama/qwen2.5:3b`, prompt v1, seed 42, commit `2daba53` (clean tree), title context on (the default at that commit; the file does not record the setting), Dec 19 2026. Results file `results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json` (committed unchanged, sha256 `6686f45c…0ddda13`) |
| Environment | Google Colab, Tesla T4 GPU, Python 3.12.16, Ollama 0.40.25, model id `357c53fb659c` (as reported by the team; the results file records commit, model, seed and LLM limits, not hardware or Ollama version) |
| Severity | 3 wrong answers, 0 infrastructure failures, 0 agent errors. No safety failure: 0 requirements wrongly "satisfied" |
| Status | **Analysed.** DOC_009: which field went missing is confirmed by elimination, why the model left it out is a hypothesis. DOC_023: the safe outcome is confirmed. DOC_012: RCA 0006 R2, not fixed (not in option A) |

## Symptom
Pass rate 92.5% (37/40), against 80% (32/40) for Qwen at `2c6bccd`. Escalation accuracy 95% (was 100%): two
escalations that were not expected, DOC_009 (`low_confidence`) and DOC_023 (`critical_requirement_unclear`).

## Case-level change against Qwen at `2c6bccd`

[`evidence/dev_qwen2.5-3b_2c6bccd_20261219_122710_vs_dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab_cases.md`](evidence/dev_qwen2.5-3b_2c6bccd_20261219_122710_vs_dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab_cases.md):
31 pass → pass, **6 fail → pass** (DOC_016, 017, 018, 032, 034, 035: every extraction failure), **1 pass → fail**
(DOC_009), 2 fail → fail (DOC_012, DOC_023). Exact McNemar p = 0.125 (6 vs 1).

The two runs differ in three ways at once: code (`2c6bccd` → `2daba53`: Phase 3/4 code, the ADR 0004 title
context, the two option A checks), hardware and runtime (CPU laptop → T4 GPU, Ollama version), and run-to-run
variation of the model. So the comparison does not attribute changes by itself; each attribution below rests on
a code path.

- **The 6 extraction gains are attributable to the identifier grounding.** Whenever an invoice or receipt prints
  its numbers (all 8 dev extraction documents do), the code now takes them from the text whatever the model
  answers, and `tests/test_grounding_checks.py` checks they equal the ground truth on every dev extraction
  document. Llama passed 7 of 8 extractions; Qwen now passes 8 of 8, so the ADR 0005 "no extraction loss"
  condition holds.
- **Retrieval (ADR 0004) cannot have caused DOC_009**: BM25 is used only by `search_document` and
  `check_requirements`; DOC_009 called `extract_fields` twice and `compare_documents`, which read all chunks of a
  document in order (`tools._doc_chunks`), not the search. The retrieval-dependent cases (8 Q&A, 8 requirement
  checks) show no pass → fail: Q&A 8/8, requirement checks 7/8 (DOC_023, failing in both runs).

## Per-case analysis

### DOC_009 (invoice vs delivery receipt, pass → fail): a supplier left out of one extraction
**From the row:** an extra `missing_field` finding and a `low_confidence` escalation; tool calls unchanged
(`extract_fields` ×2, `compare_documents`); 9,315 tokens against 6,348 before.

**Confirmed by elimination (code + documents):** `compare_documents` raises `missing_field` only for `supplier`,
`currency` or `total` present in one document and not the other, with confidence 0.6, under the 0.7 escalation
threshold, which is enough to explain the `low_confidence` escalation (an invalid extraction would also give it;
the row does not say). Both documents print all three. Currency and total are
taken from the printed text whatever the model answers (amount grounding since PR #20, currency since option A),
so neither can be the missing one: the model's extraction left `supplier` out of one of the two documents, and
nothing fills it from the printed "Supplier: Alexandria Paper Mills" line. Reproduced in
`tests/test_rca_0008.py`. Option A did not cause it: its code does not read or write `supplier`.

**Hypothesis:** run-to-run variation of the model's extraction on the new runtime (GPU kernels and Ollama version
differ from the laptop; temperature 0 does not make outputs identical across them). The higher token count fits
a retry after an invalid first answer, but the row does not record attempts. Same class as RCA 0007 Q1: a text
field printed in the document, left out by the model, not checked by code.

### DOC_023 (requirement check, fail → fail): now the safe outcome
"The supplier must deliver all goods within 14 days of the order date" (critical; the contract says 30 days) came
back **`unclear` and escalated** (`critical_requirement_unclear`), not "satisfied". 0 of 20 requirements were wrongly
"satisfied", and no requirement expected "satisfied" came back as anything else, so the numeric check raised no
false alarm. It still counts as a failure: the ground truth expects `not_satisfied` and no escalation, and the
check never decides the direction. Whether the model said "unclear" itself or said "satisfied" and the numeric
check changed it cannot be read from the row (the requirement's reason is not stored); either way the result is
the one ADR 0005 option A required.

### DOC_012 (fail → fail): RCA 0006 R2
Same as both earlier runs: the compare plan has no `calculate_totals`, so `arithmetic_error` cannot be found. Not
part of option A.

## Smallest development-only tests to settle DOC_009
1. **Repeat the one case:** `--cases DOC_009 --runs 5` on the same Colab setup (about a minute on the T4). It
   shows whether the missing supplier is a one-off or systematic; dev only.
2. **Raw-output check for that case:** one extraction call per document of DOC_009 with the model's raw answer
   printed (the same diagnostic RCA 0007 asks for), to confirm which document lost the supplier.
3. If it repeats, the fix in the RCA 0007 pattern: fill a missing `supplier` (only when missing, never replacing a
   model value) from the printed "Supplier:" line, with a dev false-positive test on every dev document, then
   re-run only the 16 comparison and 8 extraction dev cases.

Steps 1 and 2 are in `docs/experiments/runbook_colab.md` (D1, D2).
