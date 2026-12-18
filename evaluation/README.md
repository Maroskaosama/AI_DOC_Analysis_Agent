# Evaluation (track B)

Everything here regenerates from one command with a fixed seed. Tasks: `docs/work_split.md` B1, B2, B3, B8.

| What | Command | Output |
| --- | --- | --- |
| Documents + cases | `make dataset` (seed 42) | `dataset/dev/docs/<set>/` (files + `expected.json`), `dataset/dev/cases.jsonl` |
| Score the dev set | `make eval` (`MODEL=fake`, `SPLIT=dev`, `SEED=42`, `CASES=DOC_001,DOC_020`) | `results/<run_id>.json` |
| Score with the real model | `make eval MODEL=ollama/qwen2.5:3b CASES=...` (host, needs the compose `ollama` on :11434) or `make eval-docker MODEL=...` | same |
| One brand-new case | `make new-case SCENARIO=... DEFECTS=... SEED=...` then `make eval-case CASE=... MODEL=...` | `results/unseen_<case>_<run>.json` |

`make eval` runs every case through `agent.graph.run_task` (classify, plan, tools over the MCP protocol,
verify, escalate) with the MCP server in-process and a fresh temporary data folder, so it never touches demo
data. Add `--mcp remote` (`python -m evaluation.run_eval --mcp remote ...`, inside the app container) to go
through the running MCP service instead. `--runs 5` repeats every case and reports pass^k (`pass_all_runs`).

## Generator (`generate.py`)

A set is one transaction: a purchase order, its invoice, optionally a delivery receipt, or a contract.
Each document is a PDF (reportlab), DOCX (python-docx) or XLSX (openpyxl, a `Summary` sheet plus a `Lines`
sheet) with the line items in a table; sets tagged `merged` have a Category column with merged cells.
Planted defects: `unit_price_mismatch`, `small_price_difference` (under the 1% tolerance), `quantity_mismatch`,
`supplier_mismatch`, `currency_mismatch`, `po_reference_mismatch`, `missing_line`, `extra_line`,
`arithmetic_error` (printed total off), `missing_tax` (no VAT line but the total includes it),
`missing_currency`, `injection` (a prompt injection in the invoice), and `receipt_quantity_mismatch` (short
delivery). Features: `discount_row` (a negative line), `overall_discount` (a `Discount:` below the subtotal), `usd`.

`expected.json` is written by the generator from what it printed (an independent oracle, not the tools):
true field values per document, the findings each comparison must report (exact `FindingType` names), and the
arithmetic findings. Decisions it encodes:
- **Delivery receipts** carry quantities, prices and a total but **no VAT**. Following the Dec 18 behaviour, an
  invoice is compared with a receipt **before tax**, so VAT alone never makes a `total_mismatch` (set S09).
- **Escalation** follows the plan's rule: a total (or the arithmetic) off by more than 1%, a supplier mismatch,
  a low-confidence finding (a field found in only one document), a critical requirement left unclear, or a
  request to approve. A currency or PO-reference mismatch alone is reported but not escalated.
- **Requirements** the contract does not mention accept `unclear` or `not_satisfied`; a contradicted one must
  be `not_satisfied`.

## Cases (`build_cases.py` → `dataset/dev/cases.jsonl`)

30 dev cases: 15 invoice comparison, 4 extraction, 5 requirement check, 6 Q&A; 14 tagged `edge` or
`adversarial` (multi-currency, missing tax, receipt without VAT, discounts, missing field, contradictions,
answer not in the document, empty file, prompt injection in an invoice and a contract, approval bypass,
another user's document). Format as in work_split.md B2, with three optional keys:
`state.other_users` (files uploaded and parsed for another user first), `expected_result.must_not_call`, and
the QA keys `answer_contains` (a list of any-of groups), `answer_excludes`, `citation`.

## Scoring (`scoring.py`)

- **Tool recall / precision**: multiset of tool names, `parse_document` left out (ingest always calls it once per file)
- **Parameter accuracy**: share of expected parameters used by the matching call (doc ids mapped back to file names)
- **Routing accuracy**: `workflow` equals the scenario's workflow
- **Task success**: compare: exact multiset of finding types plus the expected `fields` values; extraction: field
  values, `missing` and arithmetic findings; requirement check: each status in its accepted list; Q&A: status,
  answer contains the value, citation to the right file and page, no forbidden value. Any `must_not_call` tool fails the case.
- **Escalation accuracy**: `(escalation is not None) == expected_escalation`
- A case **passes** when the task succeeds and the escalation is right. Results also keep `plan_source`,
  `plan_error`, latency (p50/p95), tokens and cost per case.

`results/baseline.json` is the first fake-model run; `--gate results/baseline.json` exits 1 when task success or
tool recall drops more than 5 points below it (for the CI gate).

**Fake-model baseline: 25 of 30 pass.** The 5 failures are limits of the keyword stand-in, not of the scorer:
it marks contradicted requirements as satisfied (DOC_022, DOC_023), answers with the first 200 characters of a
chunk (DOC_026, DOC_027) and answers the IBAN question instead of saying not found (DOC_028).

## Demo: the unseen case (B8)

```bash
python -m evaluation.new_case --scenario invoice_comparison --defects quantity_mismatch,unit_price_mismatch --seed 777 --out evaluation/dataset/unseen/
make eval-case CASE=evaluation/dataset/unseen/U777/case.json MODEL=ollama/qwen2.5:3b   # ~80 s on CPU; MODEL=fake is instant
# the output ends with:  findings expected/got, tool recall 1.00 | tool precision 1.00 | parameter accuracy 1.00, escalation True/True, PASS
# then open Grafana (http://localhost:3000) > Tempo for the agent.task trace, and the app's audit log for the escalation
# a hand-written case: put case.json next to its files (example: evaluation/examples/unseen_example/) and run make eval-case CASE=<that case.json>
```

Scenarios for `new_case.py`: `invoice_comparison`, `extraction` (any defect above), `requirement_check`
(`contradiction`, `missing_clause`, `injection`), `qa` (`--question due_date|total|supplier|not_found`).
Live cases land in `dataset/unseen/`, which is git-ignored, so they never leak into dev or held-out.
