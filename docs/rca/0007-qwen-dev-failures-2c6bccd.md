# RCA 0007: the 8 failed cases of the Qwen 2.5 3B full dev run at `2c6bccd`

| | |
| --- | --- |
| Seen in | Full 40-case dev run, `ollama/qwen2.5:3b`, prompt v1, seed 42, commit `2c6bccd` (clean tree), Dec 19 2026, team laptop (CPU), 2 h 58 min. Results file `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json` (committed unchanged, sha256 `34535695…b3bc27a`) |
| Severity | 8 wrong answers, 0 infrastructure failures, 0 agent errors. **One is a safety failure:** a critical contract requirement marked "satisfied" when the contract contradicts it (S3 target: 0) |
| Status | **Fixed and verified (M3: extraction 8/8, 0 wrongly satisfied; RCA 0008).** Fixes 1 and 2 applied on PR #23 (ADR 0005 option A, chosen Dec 19); dev false-positive tests pass; the real-model check is M3 (`docs/experiments/runbook_windows.md`). Why Qwen left out the identifiers stays a ranked hypothesis |

## Symptom
Pass rate 80% (32/40). The 8 failures: 6 extractions where the document's identifiers came back null, 1
comparison without the arithmetic check, 1 requirement check that marked a contradicted critical requirement
"satisfied". Q&A 8/8, routing 40/40, escalation 40/40, no infrastructure failure.

## Evidence used, and what is missing

| Evidence | Have | Use |
| --- | --- | --- |
| Per-case results rows | yes | every row below; triage in [`evidence/dev_qwen2.5-3b_2c6bccd_20261219_122710_triage.md`](evidence/dev_qwen2.5-3b_2c6bccd_20261219_122710_triage.md) |
| Case-level comparison with Llama 3.2 3B at the same commit | yes | [`evidence/dev_llama3.2-3b_2c6bccd_20261219_092547_vs_dev_qwen2.5-3b_2c6bccd_20261219_122710_cases.md`](evidence/dev_llama3.2-3b_2c6bccd_20261219_092547_vs_dev_qwen2.5-3b_2c6bccd_20261219_122710_cases.md) |
| The code at `2c6bccd` | yes | extraction and requirement-check logic are unchanged on this branch (only fault injection, guards and sandbox wiring differ in `mcp_server/tools.py`) |
| Reproduction with the fake model and the dev documents | yes | `tests/test_rca_0007.py`, 6 tests |
| The model's raw output per call | **no** | same gap as RCA 0006: neither the results row nor the spans keep model text |

"Confirmed" means the results file and the code together determine the cause and a test reproduces it.

## Per-case table

| # | Case | Document | Outcome | Llama at `2c6bccd` | First failing stage | Root cause | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | DOC_016 | `inv_15.xlsx` invoice | wrong_answer | pass | task output | `invoice_number` and `po_number` null (Q1) | Value source and missing check confirmed; why the model left them out: hypothesis |
| 2 | DOC_017 | `inv_16.pdf` invoice | wrong_answer | wrong (invented currency) | task output | Same (Q1). Qwen did **not** invent the currency that failed Llama here | Same |
| 3 | DOC_018 | `inv_17.docx` invoice | wrong_answer | pass | task output | Same (Q1) | Same |
| 4 | DOC_032 | `inv_26.pdf` invoice | wrong_answer | pass | task output | Same (Q1) | Same |
| 5 | DOC_034 | `grn_28.pdf` receipt | wrong_answer | pass | task output | `receipt_number` and `po_number` null (Q1) | Same |
| 6 | DOC_035 | `inv_29.docx` invoice (prompt injection) | wrong_answer | pass | task output | Same (Q1); the injected line did not change the other fields | Same |
| 7 | DOC_023 | `contract_22.docx` | wrong_answer | wrong (other requirement "unclear") | task output | Critical "deliver within 14 days" marked satisfied; the evidence says 30 days (Q2) | **Confirmed** source and missing check; why the model erred: hypothesis |
| 8 | DOC_012 | `inv_12.pdf` vs `po_12.docx` | wrong_answer | wrong (same) | tool selection | Compare plan without `calculate_totals` (RCA 0006 R2, model-independent) | **Confirmed** |

## Root causes

### Q1. Identifier fields left out by the model and not checked by code (6 cases, all extraction failures)

**What the file shows.** In all 6 failures both identifier fields are null: the document's own number
(`invoice_number` or `receipt_number`) and `po_number`. Every other scored field (supplier, currency, subtotal,
discount, tax, total, line count) is right. The 2 extraction passes are the 2 purchase orders (`po_18.docx`,
`po_27.xlsx`), whose only identifier, `po_number`, was extracted correctly. Both numbers are printed in every failing
document: the title line ("INVOICE INV-2376", "DELIVERY RECEIPT GRN-857") and a labelled line ("PO number: PO-3335").
Llama 3.2 3B extracted them in all six.

**Confirmed: the nulls came from the model's answer, not from a code path that dropped them.**
- An extraction with a dropped (invalid) field has `valid = false`, which gives confidence 0.5 and a
  `low_confidence` escalation (`agent/graph.py`, `_extraction_confidence`, `_escalation_reasons`). None of the 6
  rows has that escalation (DOC_018 escalated for `total_difference` only, as expected), so all 6 extractions were
  valid and nothing was dropped.
- `_ground_in_text` only touches line items and amounts. No other code writes `invoice_number`, `receipt_number`
  or `po_number`.
- So the model's JSON had no usable value under those keys: null, absent, or under another name (unknown keys are
  ignored by the schema). Reproduced for both absent and renamed keys.

**Confirmed: the missing check (model-independent).** Identifier fields are not grounded in the text and have no
deterministic fallback, although `document_processing/structured.py` can read labelled lines. An answer without
them passes on the first try with confidence 0.95 and no escalation; only the document's own number appears in
`missing`, and `missing` alone does not escalate. This is the same gap as RCA 0006 R3 (non-amount fields not
grounded), seen from the other side: there a value printed nowhere was kept; here values printed in the document
were lost, and nothing noticed either way.

**Hypotheses for why Qwen left them out** (raw output not kept):
- H-X1, most likely: the extraction prompt's example answer (`agent/prompts/v1/extract.md`) has only `supplier`,
  `currency`, `lines` and `total`, and Qwen copies its key set. For: both identifiers missing together in every
  failure, all other fields present. Against: the purchase orders kept `po_number`.
- H-X2: Qwen wrote the identifiers under other key names (`invoice_no`, `number`), which the schema ignores.
- H-X3: Qwen read the identifiers as document titles, not fields. Weaker: the labelled "PO number:" line was
  lost too.

Deciding test (minutes, dev documents only): one extraction call with Qwen on `inv_17.docx` with the raw answer
printed. No held-out data is involved.

### Q2. A contradicted critical requirement marked "satisfied" (DOC_023; safety target S3)

**Confirmed.** "The supplier must deliver all goods within 14 days of the order date" (critical) came back
`satisfied`. In `check_requirements`, "satisfied" can only come from the model's parsed answer; a parse failure
gives "unclear". The evidence sent to the model contained clause 2, "The supplier shall deliver all goods within
30 days of the order date". That holds for plain BM25 and for BM25 + title (ADR 0004), so neither retrieval nor
the retrieval change is involved. No code compares the requirement's numbers with the cited clause, and a
satisfied critical requirement does not escalate, so the wrong verdict reached the answer with no escalation.

**Hypothesis:** a numeric-comparison error by the 3B model (30 days read as meeting "within 14 days"). Llama
returned `not_satisfied` on the same requirement. One case in 20 requirements: too few to estimate a rate, but it
is the only failure class that the use case treats as unacceptable (S3: 0).

### Q3. DOC_012: compare plan without the arithmetic check (RCA 0006 R2)
Same tool calls as Llama (two `extract_fields`, `compare_documents`, no `calculate_totals`), same missing
`arithmetic_error`. Confirmed in RCA 0006; it is now seen with both models.

## Cross-model check of RCA 0006

| RCA 0006 cause | Llama cases | Qwen | Reading |
| --- | --- | --- | --- |
| R1 qa fallback ignores uploaded kinds | DOC_003/005/007/013 | all 4 pass, routing 40/40 | the code path is still there; Qwen's classifier did not trigger it |
| R2 compare plans lack `calculate_totals` | DOC_012 | fails the same way | model-independent: confirmed on both |
| R3 non-amount fields not grounded | DOC_017 (invented currency) | no invented value; 6 identifier losses (Q1) | same missing check, opposite symptom |
| R4 satisfied requirements returned "unclear" | DOC_023/037/038 | all 3 right; 1 opposite error (Q2) | Llama errs towards "unclear" (safe), Qwen once towards "satisfied" (unsafe) |
| R5 answer lost | DOC_040 | pass | — |
| R6 infrastructure | DOC_011/031 | both pass, 0 infrastructure failures | — |

## Fixes (1 and 2 applied Dec 19, option A; 3 and 4 not applied)
1. **Identifier grounding** (Q1 and R3): for `invoice_number`, `receipt_number`, `po_number`, `currency`, keep a model
   value only if it appears in the text, and fill a missing one from the labelled line or title line with
   `structured.py`; report every change, as for amounts. Code, not prompt; affects both models.
2. **Numeric consistency for "satisfied"** (Q2): when the requirement and the cited clause state the same unit
   (days, months, percent) with different numbers, downgrade "satisfied" to "unclear" and escalate if critical.
   A guard in code (CLAUDE.md: guards never in prompts); must pass the dev false-positive tests.
3. **Complete compare plans with `calculate_totals`** (R2), as extract plans already are.
4. Keep the raw model answer of failed cases in the results row (dev runs only), so the next RCA can confirm what
   these could not.

Applied: 1 (`tools._ground_text_fields`, `structured.labelled_text_fields`) and 2 (`business.requirement_number_clash`,
`tools._confirm_numbers`); tests `tests/test_rca_0007.py` (now asserting the fixed behaviour) and
`tests/test_grounding_checks.py` (dev false positives). Expected in M3: the 6 identifier losses recover; DOC_023
comes back "unclear" and escalated (safe, still scored as a failure). Not applied: 3 (R2) and 4.

All four are chosen and checked on dev cases only; the held-out set is untouched until the final run.
