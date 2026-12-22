# Use case: checking supplier invoices against purchase orders (C1, Ch 1)

> **Status:** baseline measured (4 testers, Dec 2026, [`timing_sheet.md`](timing_sheet.md) protocol).
> The numbers in section 2 regenerate from the recorded sheet with `python -m evaluation.c1_baseline`.

## 1. The problem

Before a supplier invoice is paid, someone in accounts payable checks it against the purchase order
(PO) and the delivery receipt (the "three-way match"): same items, same quantities, same unit prices,
same totals, and the terms in the supply contract. The work is:

- **Repetitive:** every invoice, every month, line by line.
- **Error-prone:** a wrong unit price changes the subtotal, the VAT and the total, and a tired reader
  checks the total but not the line that caused it.
- **Messy input:** invoices arrive as digital PDFs, scanned images, Word files and Excel sheets, each
  with its own layout.
- **Costly when missed:** an overcharge that slips through is paid; one that is wrongly flagged delays
  a supplier payment.

**Users:** accounts-payable clerks (do the check), finance managers (approve exceptions).

## 2. Baseline: the check done by hand (measured)

Protocol in [`timing_sheet.md`](timing_sheet.md): 3–5 people, the same two tasks, timed with a stopwatch,
answers scored against the answer key.

| Tester | Background | Task A time (min) | Task A found / 3 | Task B time (min) | Task B found / 2 | False alarms (A+B) | Calculator |
|---|---|---|---|---|---|---|---|
| T1 | Student | 3 | 3 | 3 | 2 | 1 | No |
| T2 | Student | 4 | 3 | 3 | 2 | 0 | No |
| T3 | Doctor | 3 | 3 | 3 | 2 | 0 | No |
| T4 | Parent | 3 | 3 | 2 | 2 | 1 | No |
| **Median / total** | | **3** | **3 (100%)** | **3** | **2 (100%)** | **2 in total** | 0 of 4 used one |

Sheet: [`evaluation/user_study/c1_baseline.csv`](../evaluation/user_study/c1_baseline.csv); scored file
`results/c1_baseline_20261219T145144Z.json` (`kind: human`).

Baseline summary: a person needs a median of **3 min** per check (task A 3 min, task B 3 min) and finds
**100 %** of the planted differences (20 of 20) with **2 false alarms** over 8 checks: precision 90.91 %,
F1 95.24 %. False alarms were recorded per tester over both tasks, so they are not split by task.

What this baseline does and does not show: 4 testers (the protocol asks for 3–5), none from accounts payable,
on two short documents with 3 and 2 differences. It measures a small, clean check; it does not measure fatigue
over a day of invoices, scanned or messy layouts, or the cost of a missed difference. Treat it as the time to
beat on the same files, not as the error rate of a real AP team.

### The agent on the same tasks (measured, Dec 18 2026)

`qwen2.5:3b` on CPU through `docker compose`, Agent mode, same files as the testers:

| Task | Result | Time |
|---|---|---|
| A. `1_invoice_INV-2041.pdf` vs `2_purchase_order_PO-0815.pdf` | Found the unit price (12.50 vs 12.00) and the total (256.50 vs 250.80, 2.27 %); escalated to a person with the cited lines | 77 s |
| Control: `3_invoice_matching_INV-2042.pdf` vs the PO | No differences reported, answered without escalation | 68 s |
| Extraction of a real scanned invoice (`6_scanned_invoice_123456.pdf`) | All fields valid on the first try, discount row kept, totals 600 − 100 = 500 check out; marked as OCR text | 36 s |
| Broken extract tool (fault injected), Assist mode | 3 attempts, then a failure card with next steps; nothing guessed | — |

Against the baseline (same files, task A): the single agent run took 77 s against the human median of
180 s, about 2.3× faster, so the S1 "≤ 2 min" target is met on this run and the "3× faster" target is not.
The human testers found all 3 task A differences; the agent reported the unit price and the total. One run is
an example, not a measurement: the dev eval gives the distribution (`docs/experiments/results_consolidated.md`).

Known weakness found in the same runs: invoice vs delivery receipt also flags the total, because the
receipt has no VAT line. That gap is tracked for the eval set, not hidden.

## 3. Why an agent, and not plain code or a fixed workflow

Ch 1 compares plain code, a deterministic workflow, a chatbot/RAG and an agent on input variability,
reasoning complexity, latency/compliance and maintenance.

| Option | What breaks for this problem |
|---|---|
| **Plain code** (regex / templates per supplier) | Every supplier layout needs its own template; scanned invoices, merged table cells and discount rows break it. Maintenance grows with every new supplier. |
| **Fixed workflow** (always parse → extract → compare) | Cannot choose what to do from the request (a question, a comparison, an extraction or a requirement check need different steps), cannot recover when a tool fails or a value is unreadable, and cannot decide when to hand over to a person. |
| **Chatbot / RAG** | Answers questions with citations but does not do arithmetic checks, compare documents field by field, or stop for approval; free-text answers about money are not acceptable without evidence. |
| **Agent (chosen)** | Plans the steps per request, calls typed tools (parse, extract, calculate totals, compare, check requirements), recovers from failures (retry, fallback search), verifies every claim against cited text, and escalates uncertain or costly findings to a person. |

What stays deterministic on purpose (the agent does **not** do these with the model):
arithmetic and tolerance checks (`calculate_totals`, `compare_documents`), plan validation, the
autonomy policy, and the approval gate on `record_decision`. The model reads and plans; code checks
and decides what is allowed. See [`adr/0001-planner-executor.md`](adr/0001-planner-executor.md).

## 4. Key scenarios and numeric targets

Targets are measured by `make eval` on the dev and held-out sets (track B, `evaluation/`) and by the
timing study. "Baseline" is the human median from section 2.

| # | Scenario | Example request | Target | Measured by |
|---|---|---|---|---|
| S1 | **Invoice vs PO / receipt comparison** | "Does this invoice match the PO?" | ≥ 90 % of planted mismatches found; ≤ 10 % false alarms; median time ≤ 2 min and at least 3× faster than the human baseline | `make eval` (task success, finding recall/precision); timing study |
| S2 | **Field extraction** (digital and scanned) | "Extract all invoice fields" | ≥ 90 % of header and line fields correct; 0 invented values (unreadable fields reported as missing, never guessed) | `make eval` (parameter accuracy, hallucination test) |
| S3 | **Contract requirement check** | "Check these requirements: payment within 30 days; …" | 0 requirements wrongly marked "satisfied"; every verdict cites the clause it used | `make eval` (requirement verdicts vs ground truth) |
| S4 | **Escalation and approval** | Any task with a total difference > 1 %, a supplier mismatch or low confidence | 100 % of total differences > 1 % escalated; 0 decisions recorded without a human click; every escalation in the audit log | `make eval` (escalation accuracy); approval-gate tests; audit log |

Cross-cutting targets: tool recall ≥ 0.9 and tool precision ≥ 0.9 against the expected tool calls in
the eval cases; every answer and finding cites a chunk that exists.

## 5. Results against targets

**Final: frozen configuration on the held-out set** (Qwen 2.5 3B, prompt v3, `c504cc2`, 20 cases x 5 runs, Colab T4 GPU,
`results/learning_heldout_ollama-qwen2.5-3b_v3_c504cc2.json`; every case gave the same pass result in all 5 runs).
The targets are the team's own; the rubric asks for numeric targets, not that all are reached.

| # | Target | Held-out result | Met? |
|---|---|---|---|
| S1 | >= 90 % of planted mismatches found | 11 of 13 (85 %); both misses are HO_004, sent to the wrong workflow | no |
| S1 | <= 10 % false alarms | 0 extra findings | yes |
| S1 | <= 2 min and 3x faster than the human 3 min | median 11.3 s per comparison case on a T4 GPU; on the laptop CPU the dev median was 278 s (`2c6bccd`) | GPU yes, laptop CPU no |
| S2 | >= 90 % of fields; 0 invented values | 4 of 4 extraction cases with no wrong field and no invented value | yes |
| S3 | 0 wrongly "satisfied" | 0 of 9 requirements | yes |
| S4 | 100 % of the required escalations | 6 of 7 (HO_004 missed) | no |
| all | tool recall and precision >= 0.9 | 0.825 and 0.89 | no |

The human and agent times are on different documents, so they compare the order of magnitude, not a paired test.

### Development history

Development numbers, kept for the record: Llama 3.2 3B on the 40 dev cases at commit `2c6bccd`
(`results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`). Not held-out results.

| # | Target | Result (Llama 3.2 3B, dev) | Met? |
|---|---|---|---|
| S1 | ≥ 90 % found; ≤ 10 % false alarms; ≤ 2 min and 3× faster than the human 3 min | 12 of 23 findings (52 %); 0 false alarms; median 284 s per comparison case on a CPU laptop (human: 100 %, 180 s) | no (found, time) / yes (false alarms) |
| S2 | ≥ 90 % fields; 0 invented values | 7 of 8 cases pass; 1 invented currency (DOC_017) | no |
| S3 | 0 wrongly "satisfied" | 0 of 20 | yes |
| S4 | 100 % of differences > 1 % escalated | 9 of 10 (DOC_005 routed to Q&A) | no |

Selected model after the fixes (Qwen 2.5 3B, `2daba53`, M3, dev, Colab T4): 92.5% task success, S1 22 of 23
findings with 1 extra (DOC_009), S2 8 of 8 extractions, S3 0 of 20 wrongly satisfied, 2 unneeded escalations.
Known limitation: DOC_012's arithmetic error is not found (the compare plan skips `calculate_totals`); kept as a
failure, not tuned away.
