# Phase 1 plan: core agent (Days 2–3), checked against the rubric and lectures

Exit gate: compare, extract and verify run end to end; a broken tool shows a retry, then a failure card; an escalation reaches the approval card; `make eval` scores 30 cases.
Rubric targets this phase: C1, C3, C4, C5, C13 fully; foundations for C6, C9, C12.

## 0. Carry-over: DONE in PR #3 (Dec 17), except booking the testers
- Commit today's fixes on a branch + PR (prompts, support check, Dockerfile mirror arg, CLAUDE.md)
- `app` waits for `ollama-pull` (`service_completed_successfully`); fixes the first-question failure
- CI job: `docker compose up` with `LLM_MODEL=fake` plus one Q&A smoke (protects the must-have "one-command startup")
- Confirm the 5 testers are booked (C3 needs "tested with 5+ users")

## 1. Shared contracts (first): DONE (Dec 17, PR #4)
- Pydantic `InvoiceSchema`, `POSchema`, `ReceiptSchema`, `Finding`, `RequirementResult` in `common/schemas.py`
- `AgentState` gains `findings`, `evidence`, `escalation`, `context_tokens` (C5 context budget)

## 2. Tools on the MCP server — C4, Ch 4: DONE (Dec 17, PR #5; OCR/extraction fixes PRs #9, #10)
- Table-aware parsing: PyMuPDF `find_tables`, merged-cell fill-down, one row per chunk line (found on the exam schedule; invoices need it for line items)
- `extract_fields`: LLM to schema, Pydantic validation, one retry with the errors, partial result marks missing fields
- `calculate_totals`: pure Python, no LLM (Ch 1 "plain code where code suffices")
- `compare_documents`: field-level diff with tolerance rules (1% total, price, qty, supplier, dates)
- `check_requirements`: Satisfied / Not satisfied / Unclear, each with evidence chunk ids
- `record_decision`: refuses without a human approval token; enforced in tool code (least power, Ch 4/12)
- All tools: typed schemas, `ToolError`, timeouts, backoff retries, `FAULT_<TOOL>` switch; unit tests per tool (happy + adversarial, Ch 9)

## 3. Agent — C5 Ch 5, C13 Ch 13: DONE (Dec 17), see `docs/adr/0001-planner-executor.md`
- Planner-executor with a per-workflow tool allowlist (hierarchical tool selection), max 8 steps; ADR names the archetype and why not ReAct
- `inspect` node: replan on failed/empty steps, fallback tool when one is broken
- `verify` node (reflection pattern): each claim's numbers, dates and names must appear in its cited chunk; replaces today's lexical check
- Guards: step limit, token budget, loop guard (replan on 2nd repeat, stop on 3rd); a unit test per router and guard
- Escalation: confidence < 0.7, total diff > 1%, critical requirement Unclear, or any guard trip; carries findings, evidence, reason
- Autonomy modes enforced in code: Manual = plan only, Assist = runs the plan but stops at the first failure, Agent = also recovers (replan, fallback tool); no mode can call `record_decision` (ADR 0001 explains the change from "read-only tools")

## 4. UI — C3, Ch 3: DONE (Dec 18)
- Autonomy slider wired to the modes; confidence badges per finding; failure card per broken tool
- Escalation card with Approve / Reject calling `record_decision`; audit log viewer (C13)

## 5. Evaluation foundation — C9, Ch 9
- `evaluation/generate.py`: seeded invoice/PO/receipt/contract sets (PDF, DOCX, XLSX), injected defects, merged-cell tables, ground truth
- 30 dev cases in the plan's format (state, conversation, expected tool calls + params); 20% edge/adversarial from day one
- `make eval`: tool recall, tool precision, parameter accuracy, task success, escalation accuracy into `results/<run_id>.json`
- Held-out folder created now, kept empty of prompts and exemplars (leakage cap)

## 6. C1 use case — Ch 1, FDE: DONE except the baseline (Dec 18)
- Done: problem, code vs workflow vs agent justification, 4 scenarios with targets, measured agent runs (`docs/use_case.md`, PDFs in `docs/pdf/`)
- **Deferred to Phase 3:** the human timing baseline runs in the same sessions as the 5 C3 user testers (+15 min each), using `docs/timing_sheet.md` and `docs/tester_message.md`. Not part of the Phase 1 exit gate.
- `docs/use_case.md`: timed manual baseline (3–5 people, invoice vs PO); code vs workflow vs agent justification; 4 scenarios with numeric targets

## 7. Demo-check readiness built in this phase (broken tool + escalation work; unseen case waits on step 5)
- Unseen case: generator + `make eval` accept a new case file → track B task B8 (`evaluation/new_case.py`, `make eval-case`), see `docs/work_split.md`
- Broken tool: `make break-search` / `make break-extract` show retry then failure card
- Escalation: one sample PO mismatch triggers the approval card

## Order and cut line
- Day 2: sections 0–2 and the compare workflow end to end; Day 3: sections 3–6, then rehearse the gate
- If late, cut UI polish and `check_requirements` edge cases first; never cut escalation, the broken-tool path, verify, or `make eval`
