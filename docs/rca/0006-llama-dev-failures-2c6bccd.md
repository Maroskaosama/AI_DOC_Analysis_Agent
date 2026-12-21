# RCA 0006: the 12 failed cases of the Llama 3.2 3B full dev run at `2c6bccd`

| | |
| --- | --- |
| Seen in | Full 40-case dev run, `ollama/llama3.2:3b`, prompt v1, seed 42, commit `2c6bccd` (clean tree), Dec 19 2026, team laptop (CPU). Results file `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (committed unchanged, sha256 `5f2557f3…d5618`) |
| Severity | Failed cases: 10 wrong answers, 2 infrastructure failures, 0 agent errors |
| Status | **Open.** Per-case analysis done; 3 root causes confirmed in code (DOC_012, DOC_017, and the qa fallback design behind the 4 routing failures), the rest are ranked hypotheses. No fix applied: code, prompts, dataset, scoring, ground truth and eval config are frozen until the Qwen 2.5 3B run on the same commit finishes |

## Symptom
Pass rate 70% (28/40). 12 cases failed: 4 compare requests answered as Q&A, 1 comparison without the arithmetic
check, 1 extraction with an invented currency, 3 satisfied requirements returned as "unclear", 1 Q&A answer
lost, and 2 infrastructure failures (one model-call timeout, one Ollama server error).

## Evidence used, and what is missing

| Evidence | Have | Use |
| --- | --- | --- |
| Per-case results rows (outcome, routing, tool calls with arguments, scorer details, plan source and note, errors, latency) | yes | every row below; mechanical triage in [`evidence/dev_llama3.2-3b_2c6bccd_20261219_092547_triage.md`](evidence/dev_llama3.2-3b_2c6bccd_20261219_092547_triage.md) (`make triage`) |
| The code at `2c6bccd` | yes | where each result comes from |
| Deterministic reproduction on `2c6bccd` with the fake model and the dev documents | yes | `tests/test_rca_0006.py`, 10 tests, pass on `2c6bccd` and on this branch |
| Retrieval results for each failing query (BM25 is deterministic) | yes, recomputed | in the tests |
| The model's raw output per call (classifier confidence, plan JSON, requirement reason, answer JSON) | **no** | not in the results row, and not on spans either: `llm.call` spans keep tokens, attempts and `llm.truncated`, never the text (PII policy). Deciding it needs a diagnostic re-run that records the raw outputs |
| Ollama server log and memory counters for the run | **no** | needed for the two infrastructure failures |
| The overnight 17.5% per-case file (`results/models_dev_ollama-llama3.2-3b.json`, commit `8e2aa6d`) | yes | the "Before" column below: whether a failure is new or persistent |

"Confirmed" below means the results file and the code at `2c6bccd` together determine the cause, and a test
reproduces it. "Hypothesis" means the results file narrows it down but the deciding evidence (usually the raw
model output) was not kept.

## Per-case table

| # | Case | Scenario | Outcome | Before (overnight run) | First failing stage | Class | Root cause | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | DOC_003 | invoice_comparison | wrong_answer | wrong answer, routed to qa | routing | M1 + design | Sent to `qa`, so no comparison ran (R1) | Mechanism confirmed; trigger hypothesis |
| 2 | DOC_005 | invoice_comparison | wrong_answer | wrong answer, routed to qa | routing | M1 + design | Same as DOC_003; the missed escalation follows from it (R1) | Mechanism confirmed; trigger hypothesis |
| 3 | DOC_007 | invoice_comparison | wrong_answer | infra (timeout) | routing | M1 + design | Same (R1) | Mechanism confirmed; trigger hypothesis |
| 4 | DOC_013 | invoice_comparison | wrong_answer | wrong answer, routed to qa | routing | M1 + design | Same (R1) | Mechanism confirmed; trigger hypothesis |
| 5 | DOC_012 | invoice_comparison | wrong_answer | infra (timeout) | tool selection | M2 + design | The model's compare plan left out `calculate_totals`, and plan validation does not add it for compare (it does for extract), so `arithmetic_error` could not be found (R2) | **Confirmed** |
| 6 | DOC_017 | extraction | wrong_answer | infra (timeout) | task output | M4 + design | The model returned currency `EGP`, printed nowhere in the invoice; grounding checks only amounts, so it was kept and `currency` was not reported missing (R3) | **Confirmed** |
| 7 | DOC_023 | requirement_check | wrong_answer | infra (timeout) | task output | M4 or M5 | "termination needs 90 days written notice": the clause was in the evidence, the model call returned `unclear` (R4) | Retrieval ruled out; model judgement vs unparseable answer: hypothesis |
| 8 | DOC_037 | requirement_check | wrong_answer | infra (timeout) | task output | M4 or M5 | "must hold an ISO 9001 certificate" (critical): same as DOC_023; the unclear critical requirement then escalated (R4) | Same |
| 9 | DOC_038 | requirement_check | wrong_answer | infra (timeout) | task output | M4 or M5 | "termination needs 60 days written notice": same as DOC_023 (R4) | Same |
| 10 | DOC_040 | qa | wrong_answer | wrong answer, not found | task output | M4 or M5 | The only chunk, which holds "24 month warranty", was retrieved; the answer came back empty (R5) | Retrieval ruled out; three model-side mechanisms, not distinguishable from the file |
| 11 | DOC_011 | invoice_comparison | infra_failure | infra (timeout) | infrastructure | I | The `plan` model call timed out at 300 s, twice (R6) | Proximate cause confirmed; why the call was that slow: hypothesis |
| 12 | DOC_031 | invoice_comparison | infra_failure | infra (timeout) | infrastructure | I | Ollama returned a server error on the first `extract_fields`: its internal `/tokenize` connection was closed (R6) | Proximate cause confirmed; why the runner connection closed: hypothesis |

Classes: I infrastructure, M1 routing, M2 planning, M3 arguments, M4 reading, M5 generation, T tool, E
escalation policy, C case or scorer question (taxonomy below). No case was classed T or C: the deterministic
tools and the expected results checked out on every case looked at.

## Root causes

### R1: compare requests answered as Q&A (DOC_003, DOC_005, DOC_007, DOC_013)
**Facts from the results file.** All four have `workflow = qa`, `plan_source = template`, a single
`search_document` call with the request as the query, and no findings. They are exactly the 4 routing misses
behind routing accuracy 90%. All four requests are yes/no "Do/Does … match …?" questions: "Do the quantities and
prices on the invoice match the PO?", "Does this invoice match the purchase order? Check every line.", "Does the
invoice match the purchase order it refers to?", "Does the invoice match the PO, discounts included?". DOC_005
expected an escalation and got none, which is one of the two escalation misses; it follows from the routing.
Each case had an invoice and a PO uploaded. **Persistent:** DOC_003, DOC_005 and DOC_013 were routed to `qa` in the
overnight run on the old code too (DOC_007 timed out there before routing), so this is not a regression of
PR #19/#20.

**Confirmed mechanism (code at `2c6bccd`, `agent/graph.py` `classify`).** The workflow comes from one model call;
when the model names an unknown workflow or reports confidence below `CLASSIFY_MIN_CONFIDENCE = 0.7`, the agent
falls back to `qa`. The fallback ignores what was uploaded: two documents of kinds invoice and PO still run as
Q&A. Reproduced: `test_a_compare_request_with_low_classifier_confidence_runs_as_qa_on_an_invoice_and_po`.

**Not established: which of the two triggers fired.** The classifier's output is not in the results row.

| # | Hypothesis | For | Test that decides |
| --- | --- | --- | --- |
| H-R1 | The model answered `qa`: a "Does X match Y?" question reads as a yes/no content question, the prompt's qa description lists "is there..." | all four are phrased as questions; DOC_014 "Does this invoice match the purchase order?" was routed right (it is the prompt's compare example with "PO" spelled out) | diagnostic re-run of the 4 cases recording the classifier's raw JSON |
| H-R2 | The model answered `compare` with confidence < 0.7, and the fallback turned it into `qa` | the fallback exists for exactly this; a 3B model's self-reported confidence is noisy | same re-run: `workflow` and `confidence` |

Either way the design point is confirmed: with an invoice and a PO uploaded, the safe default is not `qa`. The
fix candidates (not applied, frozen): fall back using the uploaded document kinds, or ask the model again with the
file kinds in the prompt (new prompt version, never v1 in place).

### R2: compare plan without the arithmetic check (DOC_012)
**Facts.** `plan_source = model`, `plan_error = null`; tools called: `extract_fields` ×2, `compare_documents`.
The expected plan also has `calculate_totals` on the invoice (tool recall 75%). Findings: expected
`arithmetic_error` + `total_mismatch`, got `total_mismatch`. The escalation was right (`total_difference`).

**Confirmed root cause.** `arithmetic_error` is produced only by `calculate_totals` (`mcp_server/business.py`).
`planning.validate_plan` adds a missing `calculate_totals` for extract plans but not for compare plans, so the
model's three-step plan was accepted as is. The template plan, which has the step, finds both findings on the same
documents. Reproduced: `test_plan_validation_adds_calculate_totals_to_extract_plans_but_not_to_compare_plans`,
`test_doc_012_arithmetic_error_needs_calculate_totals`. This is the same class as RCA 0004 (a plan checked for
allowed tools, not for completeness), in the compare workflow.

### R3: invented currency kept (DOC_017)
**Facts.** Field `currency`: expected none (and `missing: ["currency"]`), got `EGP`; every other field and the line
count were right (the scorer stops at the first failed check, so the findings were not compared). The invoice (`S16/inv_16.pdf`) prints no currency anywhere; the supplier is
"Giza Medical Supplies".

**Confirmed root cause.** `extract_fields` grounds the amounts (subtotal, discount, tax, total, line items) in the
printed text (RCA 0002), but not the non-amount fields, so a value the model supplied from outside the document
was kept and `currency` was not reported missing. Reproduced: `test_doc_017_a_currency_printed_nowhere_is_kept`.
Why the model said EGP (an Egyptian supplier name) is a plausible reading, not something the file shows, and it
does not matter for the fix: "no citation, no claim" applied to every extracted field.

### R4: satisfied requirements returned as "unclear" (DOC_023, DOC_037, DOC_038)
**Facts.** Coverage 100% in all three; every other requirement in these cases was judged right. The misses:
DOC_023 "termination needs 90 days written notice", DOC_037 "the supplier must hold an ISO 9001 certificate"
(critical, so it also escalated with `critical_requirement_unclear`: the second escalation miss), DOC_038
"termination needs 60 days written notice". The same 60-day termination requirement was judged `satisfied` in
DOC_037 and `unclear` in DOC_038. All three used the template plan after the model's plan was rejected
(`'extract_fields' is not allowed in the verify workflow`), but so did DOC_021, DOC_022, DOC_024 and DOC_036,
which passed, so the plan rejection is not the cause.

**Ruled out: retrieval.** BM25 is deterministic; on the `2c6bccd` code the top-3 excerpts for each requirement
contain the clause ("Either party may terminate this agreement with 90 days written notice", "The supplier must
hold a valid ISO 9001 certificate…", "…with 60 days written notice"). So the tool did not return "no relevant text
found"; the `unclear` came from the `check_requirement` model call. Reproduced:
`test_the_satisfying_clause_is_in_the_evidence_sent_to_the_model`.

**Not established: why the model call gave `unclear`.**

| # | Hypothesis | For | Test that decides |
| --- | --- | --- | --- |
| H-V1 | The model judged it unclear (paraphrase gap: "needs" vs "may terminate with"; an extra page-2 excerpt in DOC_037/038) | the same requirement got both answers in two cases, which looks like reading variance | diagnostic re-run of the 3 cases recording the model's raw answer and `reason` |
| H-V2 | The answer was not valid JSON, which the tool records as `unclear` with reason "model answer was not valid" | the results row cannot tell the two apart (mechanism reproduced: `test_an_unparseable_requirement_answer_is_recorded_as_unclear`) | same re-run; if Tempo kept the run's spans, `llm.truncated=true` on a `check_requirement` call supports H-V2 (a cut-off JSON) |

### R5: Q&A answer lost (DOC_040)
**Facts.** "How long is the warranty on the equipment?": `status = not_found`, no answer, no citation, no error,
20 s. **Persistent:** the overnight run on the old code returned the same (not found, no error). The document has one chunk, which says "All equipment carries a 24 month warranty".

**Ruled out: retrieval.** That chunk is retrieved first (`test_doc_040_the_retrieved_chunk_holds_the_answer`).

**Not established, three mechanisms that all leave the same row** (code at `2c6bccd`, `agent/graph.py` `compose`):

| # | Hypothesis | Test that decides |
| --- | --- | --- |
| H-Q1 | The model answered but cited no id that maps to a chunk; "no citation, no claim" dropped the answer without recording why (reproduced: `test_an_answer_without_a_usable_citation_becomes_not_found_with_no_error`) | diagnostic re-run recording the raw answer JSON |
| H-Q2 | The model returned `"answer": null` (read the chunk as not answering) | same |
| H-Q3 | The answer was not valid JSON and was treated as "no answer" | same; if Tempo kept the run's spans, `llm.truncated=true` on the `answer` call supports it |

Confirmed design gap, whichever it was: a dropped answer leaves no trace in the results row, which is why this
case cannot be closed from the file.

### R6: the two infrastructure failures (DOC_011, DOC_031)
**Facts.**
- DOC_011: `timeout` in `llm:plan`: "Read timed out. Timeout passed=300.0, time taken=300.064 seconds", latency
  613 s, i.e. the call and its one retry both ran into the 300 s limit (`max_retries 1`). The case used 358 tokens in
  total before it failed. The same request form ("Does invoice X match purchase order Y?") passed on
  DOC_001 in 134 s.
- DOC_031: `server_error` in `tool:extract_fields`: Ollama answered `Post "http://127.0.0.1:44033/tokenize": http:
  server closed idle connection`, i.e. the Ollama server lost the connection to its own model runner. Latency
  1,747 s, the longest case of the run. The later `extract_fields` calls in the same case succeeded, and the next
  cases (DOC_032 onward) passed, so the server recovered without the runner stopping the run.
- The case latencies add up to the run's wall time (10,379 s vs 10,381 s), so there was no pause between cases.
  That rejects H4 of RCA 0001 (host sleep) for gaps between cases in this run; a pause inside a case is not
  excluded.

**Proximate causes confirmed** (from the error messages). **Why** the plan call took over 300 s and why the
runner connection closed are not established. The leading hypotheses are RCA 0001's H1 (memory pressure: the
runner restarting would explain both a stalled call and a closed internal connection) and H2 (a long generation
holding the single request slot). Test: the memory log and `docker compose logs ollama` from
`docs/phase4_runbook_windows.md` section 3 on the next long run. Both failures count as failed cases in every
headline number.

## Summary by root cause

| Root cause | Cases | Confirmed? | Fix location (after the Qwen run) |
| --- | --- | --- | --- |
| R1 qa fallback ignores uploaded document kinds | 4 | mechanism yes, trigger no | `agent/graph.py` classify, or a new classify prompt version |
| R2 compare plans not completed with `calculate_totals` | 1 | yes | `agent/planning.py` validate_plan |
| R3 non-amount extracted fields not grounded | 1 | yes | `mcp_server/tools.py` grounding |
| R4 `unclear` on satisfied requirements | 3 | retrieval ruled out; model cause no | first keep the model's `reason` in the results row; then decide |
| R5 answer lost | 1 | retrieval ruled out; model cause no | first record why an answer was dropped; then decide |
| R6 infrastructure | 2 | proximate yes, trigger no | RCA 0001 |

R4 and R5 share an observability gap: the results row keeps the verdict but not the model's raw answer, so a
model judgement and a parse failure look the same. Keeping the requirement `reason` and the drop reason in the
row is what closes them; spans do not help, because they never carry model text.

## Before/after at case level
Against the overnight run on the same 40 cases (`docs/experiments/llama_before_after.md`): 4 of these 12
failures are persistent wrong answers (DOC_003, 005, 013, 040: R1 and R5), 6 were infrastructure failures before
and are now wrong answers (DOC_007, 012, 017, 023, 037, 038: R1-R4, exposed once the cases ran to the end), and 2
are infrastructure failures in both runs (DOC_011, 031). No case that passed before fails now.

## Cross-model check (after the Qwen 2.5 3B run on `2c6bccd`)
For each case: failed on both models, Llama only, or Qwen only (`make drift-runs REF=<llama> CUR=<qwen>`, which
now also prints the exact McNemar test on the matched cases). A case failing on both with the same symptom points
at the tool, policy or case (T, E, C); one model only points at that model (M1-M5). R2 and R3 are model-
independent gaps and should be fixed whatever Qwen shows. Held-out failures stay unread until the final run.

## Method (for the next run)
1. `make triage RUN=results/<run>.json` writes the mechanical table (first failing stage) to `docs/rca/evidence/`.
2. Per case: the row's evidence, the code at the run's commit, the case documents, then a reproducing test.
   Stop at the first point that explains the failure; say "hypothesis" until the deciding evidence is in hand.
3. Do not change the case, the ground truth or the scorer; a doubtful case is written down for the team (class C).

### Failure taxonomy

| Code | Class | Fix lives in |
| --- | --- | --- |
| I | Infrastructure (timeout, refused connection, server error) | compose, `agent/llm.py` bounds, hardware |
| M1 | Model: routing | classify prompt (new version) or rule |
| M2 | Model: planning (missing or extra tool) | `agent/planning.py` validation / template |
| M3 | Model: arguments | planning validation, tool input checks |
| M4 | Model: reading (right input, wrong conclusion or value) | grounding in code, prompt version |
| M5 | Model: generation (loop, truncation, unparseable output) | `agent/llm.py` recovery, fallback |
| T | Tool (parser, search miss, arithmetic) | `mcp_server/tools.py`, `document_processing/` |
| E | Escalation policy | `agent/graph.py` policy |
| C | Case or scorer question | not changed now; noted for the team |

## Fix
None yet, by decision (frozen until the Qwen run finishes). Proposed order afterwards: R2 and R3 (confirmed,
small, model-independent), then the observability change that decides R4 and R5, then R1.

## Verification
- `tests/test_rca_0006.py` (10 tests) reproduces R1-R5's mechanisms on the dev documents with the fake model; run
  on the `2c6bccd` tree and on this branch, all pass. They assert today's behaviour: when a fix lands, the matching
  test fails on purpose and is updated with this file.
- `tests/test_triage_failures.py`: the triage reads only the results file and never overwrites.
- Metrics: every summary number in the results file was recomputed from its 40 rows with
  `evaluation.scoring.summarize` and matches.

## Open
1. Decide H-R1 vs H-R2, H-V1 vs H-V2, H-Q1-H-Q3: needs the raw model outputs (a diagnostic re-run of those 8
   cases that records each model call's raw output; it needs a small capture hook, so it waits for the freeze to end). A re-run is a new results file, never a replacement.
2. R6 / RCA 0001: memory log and Ollama log on the next long run.
3. Repeat the triage on the Qwen run and fill the cross-model check.
