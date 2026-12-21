# RCA 0002: False arithmetic errors on an invoice that matches its PO (DOC_001)

| | |
| --- | --- |
| Seen in | qwen2.5:1.5b development smoke test (4 dev cases), PR #19 code, Dec 19 2026 |
| Severity | Wrong result: two false findings and a needless escalation |
| Status | Fixed (PR #20) and verified |

## Symptom
On DOC_001 (invoice and PO that match), `calculate_totals` reported two arithmetic errors, so the agent escalated
a correct invoice.

## Evidence
Smoke-test result for DOC_001 (wrong answer); a regression test reproduces both findings from a model answer with
one dropped line row and one invented discount
(`tests/test_smoke_regressions.py::test_without_grounding_the_same_answer_gives_the_false_findings`).

## Five whys
1. Why two arithmetic errors? The subtotal and total computed from the extracted lines did not match the
   extracted totals.
2. Why did they not match? The extracted values were wrong: a row was dropped and a discount appeared that is
   not on the invoice. `calculate_totals` itself is plain Python and was right.
3. Why were wrong values used? `extract_fields` validated the model's JSON against the schema (types, required
   fields) but never checked the amounts against the document text.
4. Why was that enough before? The fake model reads labelled text deterministically, and the larger models made
   fewer such errors, so the gap did not show in CI.
5. Why does a 1.5B model do this? Small models drop table rows and hallucinate fields under a long prompt;
   that is expected behaviour to design around, not a bug to prompt away.

## Root cause
Model-extracted amounts were trusted without grounding them in the printed document ("no citation, no claim"
was applied to findings but not to extracted numbers).

## Fix (PR #20, code only; prompts stay v1/v2)
`mcp_server/tools.py::_ground_in_text`: line items come from the labelled table rows the parsers print when every
row validates; printed subtotal, discount, tax and total ("Label: value") win over the model's value; an amount
printed nowhere is dropped and reported. Every change is listed in the result's `corrections`, shown to the user.

## Verification
- `tests/test_smoke_regressions.py`: misread amounts corrected (no false findings), correct extraction untouched,
  an amount not in the document never kept.
- Fake-model dev eval unchanged (32/40); `make eval-gate` green.
- Llama 3.2 3B smoke test on PR #20 code: DOC_001 passed (part of 4/4; 4 cases, not a benchmark).

## Open
None. The full 40-case runs will show whether other extraction errors remain.
