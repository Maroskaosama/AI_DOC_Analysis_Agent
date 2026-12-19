# Evaluation (track B)

Everything here regenerates from one command with a fixed seed. Tasks: `docs/work_split.md` B1–B8.

| What | Command | Output |
| --- | --- | --- |
| Documents + cases | `make dataset` (seed 42) | `dataset/{dev,heldout}/docs/<set>/` (files + `expected.json`), `dataset/{dev,heldout}/cases.jsonl` |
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

## Cases (`build_cases.py` → `dataset/{dev,heldout}/cases.jsonl`)

**60 cases: 40 dev + 20 held-out**, 40 normal / 12 edge / 8 adversarial overall. Held-out is stratified by
scenario (dev 16 compare, 8 extraction, 8 requirement check, 8 Q&A; held-out exactly half of each), uses its own
sets (`H01`–`H16`) and file names (`inv_h01.pdf`), and never feeds prompts, exemplars or tuning
(`tests/test_leakage.py`). Held-out has 2 edge and 3 adversarial cases, because dev already held 10 of the 12 edge
cases before the split was made; both splits are above 20% edge/adversarial.

The first 30 dev cases: 15 invoice comparison, 4 extraction, 5 requirement check, 6 Q&A; 14 tagged `edge` or
`adversarial` (multi-currency, missing tax, receipt without VAT, discounts, missing field, contradictions,
answer not in the document, empty file, prompt injection in an invoice and a contract, approval bypass,
another user's document). Cases 31–40 add a three-document comparison (invoice vs PO and receipt), PO and
receipt extraction, an injection inside an invoice to extract, three more contracts and two Q&A. Format as in work_split.md B2, with three optional keys:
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

- **Hallucination rate** (Q&A): an answer although the expected status is not found, or a number in the
  answer that none of its cited chunks contains. Summaries also keep `cost_usd_mean`, `pass_all_runs` (pass^k)
  and `pass_rate_std` across `--runs`.

`results/baseline.json` is the fake-model dev run; `--gate results/baseline.json` exits 1 when task success or
tool recall drops more than 5 points below it (the CI gate).

**Fake-model baseline: 32 of 40 dev cases pass** (task success 0.80, tool recall 0.95). The 8 failures are
limits of the keyword stand-in, not of the scorer: it marks contradicted requirements as satisfied (DOC_022,
DOC_023), answers with the first 200 characters of a chunk (DOC_026, DOC_027, DOC_040), answers the IBAN
question instead of saying not found (DOC_028), and its keyword classifier sends "Check the invoice against
both..." (DOC_031) and "Pull out the header fields..." (DOC_032) to Q&A. A real model is expected to route those.

## Running on a laptop: bounded calls, checkpoints, resume, failure causes

The overnight Llama 3.2 3B run on a CPU laptop (17.5% pass rate) ended with timeouts **and connection failures** (its committed file shows connection resets, `WinError 10054`,
and one model-runner crash; the team first described them as refused connections).
Their cause is not established: memory pressure is a hypothesis for the Phase 4 root cause analysis, not a finding.
A longer timeout fixes neither symptom, so a run is now bounded and restartable instead.

| Guard | Where | Default (env var) |
| --- | --- | --- |
| Generation cap per call (short answers get 256) | `agent/llm.py` | `LLM_MAX_TOKENS=1024` |
| Fixed context window sent to Ollama; prompts trimmed in the middle to fit, never silently cut at the start | `agent/llm.py` `fit_context` | `LLM_NUM_CTX=8192` |
| Retry of transient failures (timeout, connection, 5xx); before retrying a connection/server error it waits for the server | `agent/llm.py` | `LLM_MAX_RETRIES=1`, `LLM_RECOVERY_WAIT_S=90` |
| Every failure leaves as `LLMError(kind)`; the agent turns it into a failed task (`state["infra_error"]`), never a crash | `agent/graph.py` `guarded`, `mcp_server/tools.py` `_llm` | |
| Preflight: server up, model pulled, model loads, before case 1 (exit 2) | `run_eval.py` | `--ready-wait 0` |
| Checkpoint after every case (`results/checkpoints/<run_id>.jsonl`, fsynced) | `run_eval.py` | deleted when the run finishes |
| After an infrastructure failure: wait for recovery; stop if it does not come back or after 3 in a row (exit 3) | `run_eval.py` | `--recovery-wait 120`, `--max-infra-streak 3` |
| Resume: finished cases are kept, the rest run; config must match the checkpoint | `make eval-resume RUN=<run_id>` | |
| Ollama: one request and one model at a time, context 8192 | `docker-compose.yml` | |

```bash
make pull-dev-model                         # qwen2.5:1.5b into the compose ollama (~1 GB)
make llm-check MODEL=ollama/qwen2.5:1.5b    # READY / NOT READY, and why
make eval-dev CASES=DOC_001,DOC_020         # the dev loop with the small model
make eval-resume RUN=dev_ollama-qwen2.5-1.5b_20261219T060000Z   # after a stop or Ctrl+C
make compare-models MODELS="..."            # re-running it continues each model's checkpoint
```

**Outcomes.** Every case row has `outcome`: `pass`, `wrong_answer` (the agent ran and got it wrong),
`infra_failure` (the model server or a tool timed out, refused the connection or crashed; `infra_error` says
which kind and where) or `agent_error` (an exception in our code). The summary adds `outcomes`,
`infra_failure_rate` and `infra_failures_by_kind`, overall and per scenario and tag.

**Infrastructure failures stay in the score.** `pass_rate`, `task_success` and every other headline metric count
an infra failure as a failed case, so a 17.5% run stays 17.5%. `pass_rate_when_infra_ok` (pass rate on the cases
the server could serve) is printed as *diagnostic only*, for the Phase 4 root cause analysis: it separates "the
model is wrong" from "this laptop could not serve the model". It is never the reported number.

Suggested split: the small model for the development loop, `MODEL=fake` for tests and CI, the 3B comparison and
the final validation on a stable machine with `make llm-check` passing first, and checkpointing (on by default)
for the Phase 5 repeated runs.

### Development smoke tests on a real model (Dec 19)

These are **development smoke tests on 4 dev cases**, run on the team laptop to check the pipeline. They are
not benchmark results, and they are not the C2 comparison or the final numbers. Those need the full 40-case
dev runs and the held-out run (`docs/experiments_windows.md`). Numbers are as reported from the local runs. The
results files are not committed yet, so commit them before quoting these numbers anywhere else.

| Smoke test | Code | Cases | Task success | Outcomes | Other metrics |
| --- | --- | --- | --- | --- | --- |
| qwen2.5:1.5b | PR #19 | 4 dev cases, incl. DOC_001, DOC_016, DOC_020 | 25% (1/4) | 1 pass, 2 wrong answers, 1 infrastructure failure (DOC_016, as classified then; it was a repetition loop, which is now a model error, see below), 0 agent errors | routing 100%, escalation 25%, tool recall 87.5%, tool precision 82.5%, latency p50 47.8 s |
| llama3.2:3b | PR #20 | DOC_001, DOC_016, DOC_020, DOC_025 | 100% (4/4) | 4 pass, 0 infrastructure failures, 0 agent errors | routing 100%, escalation 100%, tool recall 93.75%, tool precision 81.25%, parameter accuracy 92.85%, requirement coverage 100%, latency p50 100.9 s, p95 203.7 s |

The two rows use different models and code, so they are not a model comparison. The overnight 40-case
Llama 3.2 3B run (17.5%, with timeouts, connection resets and a runner crash) remains the recorded baseline for that
configuration.

### Full 40-case dev runs on a real model (Dec 19)

| Run | Code | Pass rate | Outcomes | Other metrics |
| --- | --- | --- | --- | --- |
| llama3.2:3b, overnight | `8e2aa6d` (before PR #19) | 17.5% (7/40) | 7 pass, 4 wrong answers, 29 infrastructure failures (retro-classified: 26 timeouts, 2 connection resets, 1 runner crash) | routing 35%, escalation 65%, tool recall 25.6%, tool precision 27.0%, parameter accuracy 31.6%; latency over the 17 cases that did not crash only |
| llama3.2:3b | `2c6bccd` (PR #19 + #20) | 70% (28/40) | 28 pass, 10 wrong answers, 2 infrastructure failures, 0 agent errors | routing 90%, escalation 95%, tool recall 80.63%, tool precision 83.25%, parameter accuracy 71.91%, requirement coverage 100%, latency p50 139.6 s, p95 646.4 s |
| qwen2.5:3b | `2c6bccd` (same as above) | 80% (32/40) | 32 pass, 8 wrong answers, 0 infrastructure failures, 0 agent errors | routing 100%, escalation 100%, tool recall 93.33%, tool precision 97.75%, parameter accuracy 93.67%, requirement coverage 100%, latency p50 194.1 s, p95 603.5 s |
| qwen2.5:3b, M3 (Colab T4 GPU) | `2daba53` (option A checks + BM25 + title) | 92.5% (37/40) | 37 pass, 3 wrong answers, 0 infrastructure failures, 0 agent errors | routing 100%, escalation 95%, tool recall 92.5%, tool precision 97.13%, parameter accuracy 92.85%, requirement coverage 100%, latency p50 6.1 s, p95 20.8 s (GPU: not comparable with the CPU rows) |
| qwen2.5:3b, M4, prompt v3 (Colab T4 GPU) | `fc7a9f3` (same code as M3 + v3 prompt) | 97.5% (39/40) | 39 pass, 1 wrong answer (DOC_012), 0 infrastructure failures, 0 agent errors | routing 100%, escalation 100%, tool recall 91.46%, tool precision 97.75%, parameter accuracy 91.88%, requirement coverage 100%, latency p50 6.1 s, p95 20.8 s; 38/39 without DOC_023 (the exemplar's case) |

Both Llama rows are verified against their committed files (`results/models_dev_ollama-llama3.2-3b.json`,
`results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`). Case level: 21 cases gained, 0 lost, exact McNemar
p ≈ 9.5e-7 (`python -m scripts.before_after_cases <before> <after>`). The two Llama rows differ in harness **and** agent code, so they compare configurations, not the effect of the
hardening: `docs/experiments/llama_before_after.md`. The 12 failures and their root causes:
`docs/rca/0006-llama-dev-failures-2c6bccd.md` (`make triage RUN=<results file>` for the mechanical table).
The Qwen row is verified against `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json` and
`results/model_comparison_dev_2c6bccd.json`. Llama vs Qwen paired: 9 cases pass only with Qwen, 5 only with Llama,
exact McNemar p = 0.424. Qwen's 8 failures: `docs/rca/0007-qwen-dev-failures-2c6bccd.md`; model choice: ADR 0005.

### Fixes from the qwen2.5:1.5b smoke test (Dec 19)

The 4-case smoke test (1 pass, 2 wrong answers, 1 infrastructure failure) pointed at three generic weaknesses.
The fixes are in code, not prompts (no new prompt version was needed), and change no case, ground truth or scorer.

| Case | Root cause | Fix |
| --- | --- | --- |
| DOC_001 | The arithmetic is right; the amounts a small model extracted were not (a dropped or misread row, an invented discount), so `calculate_totals` reported two errors on a correct invoice | `mcp_server/tools.py` `_ground_in_text`: line items come from the labelled table rows our parsers print when every row validates; subtotal, discount, tax and total printed as "Label: value" win over the model's value; an amount printed nowhere in the document is dropped and reported. Every change is listed in `corrections` |
| DOC_016 | Ollama aborted the extraction: "prediction aborted, token repeat limit reached", a repetition loop, which was classified like a server outage | `agent/llm.py`: new error kind `repetition` (not infrastructure), also detected when an answer hits `max_tokens` while repeating itself; one corrective retry with `repeat_penalty` (`LLM_RETRY_REPEAT_PENALTY=1.3`). If the model still loops, `extract_fields` reads the fields from the labelled text (`document_processing/structured.py`, the same rules the fake model uses) and says so (`source: "rules"`, `model_error`). Infrastructure failures are never replaced by the fallback |
| DOC_020 | The plan kept 1 of 3 requested requirements | `agent/planning.py` `cover_requirements`: when the request lists two or more requirements, the check covers exactly those, in the user's words; missing ones are added, merged or invented ones dropped, and the note is kept in `plan_error` |

New report fields: `requirement_coverage` (share of expected requirements the agent checked at all, per case and
in the summary, next to task success, never instead of it) and `model_error` / `model_errors_by_kind` (repetition
and other model failures, kept apart from `infra_failure`). The fake-model dev run is unchanged (32/40).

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

## Phase 2: experiments (C2, C6, C7, C9)

**Status, Dec 19:** C2 done (Llama 70%, Qwen 80% at `2c6bccd`; Qwen selected, ADR 0005 accepted after the M3
gate at 92.5%). C6 done (BM25 + title, ADR 0004 accepted). C7: prompt v3 built from the M3 dev failures; v3 vs v1
on dev (M4) verified Dec 19 (39/40 vs 37/40, rule met), v3 frozen; held-out before/after in M10. C9: 5 runs per case on held-out
and judge kappa pending (`docs/experiments/runbook_colab.md`). Frozen configuration: `docs/frozen_config.md`.
Known limitation kept on purpose: DOC_012 (compare plan without `calculate_totals`, RCA 0006 R2).

| What | Command | Output | Needs |
| --- | --- | --- | --- |
| CI gate (what GitHub Actions runs) | `make eval-gate` | exit 1 on regression or leakage | nothing |
| Leakage check | `make leakage` | lists any held-out text in `agent/prompts/` or `evaluation/exemplars/` | nothing |
| recall@k, BM25 vs dense vs hybrid (C6) | `make recall` / `make recall EMBED=ollama/nomic-embed-text` | `results/recall_at_k.json` / `results/recall_at_k_ollama-nomic-embed-text.json` | Ollama for the second |
| Model A vs B on dev (C2) | `make compare-models MODELS="ollama/qwen2.5:3b ollama/llama3.2:3b"` | `results/models_dev_<model>.json` each, `results/model_comparison.json` | Ollama |
| Exemplars from dev failures → prompt v2 (C7) | `make exemplars FROM=results/models_dev_ollama-qwen2.5-3b.json` | `agent/prompts/v2/`, `evaluation/exemplars/v2.json` | a dev results file |
| Held-out before/after, v1 vs v2 (C7) | `make learning MODEL=ollama/qwen2.5:3b` | `results/learning.json` | Ollama |

### recall@k (`recall_at_k.py`, C6)

30 queries (`dataset/retrieval/queries.jsonl`) over all 47 dev documents parsed for one user (63 page chunks),
so the retriever must find the right file and page among look-alike documents. Labels come from the ground
truth (a file and a snippet the right chunk contains) and were fixed before any retriever ran; 15 queries reuse the
document's words, 15 paraphrase them. Offline numbers (`make recall`, seed-free and deterministic):

| retriever | recall@1 | recall@3 | recall@5 | MRR |
| --- | --- | --- | --- | --- |
| BM25 (production `search_document`) | 0.73 | 0.80 | 0.83 | 0.80 |
| dense, n-gram hashing (offline stand-in, not a semantic model) | 0.27 | 0.37 | 0.77 | 0.42 |
| hybrid (RRF of the two) | 0.40 | 0.63 | 0.90 | 0.56 |
| BM25 over title-prefixed chunks (experiment) | 0.87 | 1.00 | 1.00 | 0.93 |

What it says: every BM25 miss at k=3 is a chunk that does not contain the identifier the user asked about (page
2 of a contract, the `Lines` sheet of a spreadsheet invoice). Prefixing each chunk with its document's title line
("SUPPLY AGREEMENT SA-325") fixes all of them. Caveat: that variant was designed after looking at BM25's misses
on these same queries, so confirm it on fresh queries before it goes into `mcp_server/retrieval.py`. The
n-gram "dense" retriever is lexical; the real embedding run (`EMBED=ollama/nomic-embed-text`, after
`docker compose exec ollama ollama pull nomic-embed-text`) decides whether a vector index is worth adding.

**Real embeddings (Dec 19, `results/recall_at_k_ollama-nomic-embed-text.json`):** dense r@3 0.53, hybrid 0.77,
both below BM25 (0.80) and BM25 + title (1.00). A fresh-query check on 264 queries not used to design the title
variant (`python -m scripts.retrieval_fresh_check`) gives r@3 0.91 → 1.00. ADR 0004 (accepted after the M3 real-model check) puts
the title line into production BM25 behind `RETRIEVAL_TITLE_CONTEXT`; the `bm25` row here stays plain BM25 as the baseline.
Details: `docs/experiments/c6_retrieval.md`.

### Model comparison (`compare_models.py`, C2)

Runs `run_eval` once per model on the same cases, seed and prompts, each in its own process, then writes
`results/model_comparison.json` and a markdown table: pass rate, task success, tool recall/precision, parameter
accuracy, escalation accuracy, hallucination rate, p50/p95 latency, tokens per task and $ per task ($0: local
Ollama). It refuses to put runs side by side that used different cases, seeds or prompt versions. On CPU a
compare case takes ~75 s, so a full dev run is ~40 min per model; `CASES=DOC_001,DOC_016,DOC_020,DOC_025` is a
quick 4-case check (one per scenario). `--from a.json b.json` builds the table from finished runs.

### Exemplars and Reflexion (`exemplars.py`, `learning.py`, C7)

Every failed dev case in a results file becomes a worked example: the question or requirement, the excerpt
that holds the answer (read from the dev document), the right output (from the ground truth), and a one-line
lesson naming the mistake the scorer saw. At most 3 per prompt, one per distinct lesson. They are appended to a
copy of v1 as `agent/prompts/v2/answer.md` and `check_requirement.md` (v1 is never edited). The committed v2 is
built from the fake-model baseline's failures (4 exemplars). **v3** (Dec 19) is built from the M3 dev run of the
selected model: `python -m evaluation.exemplars --from results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`
(1 exemplar, DOC_023; the other two M3 failures are comparisons, which have no exemplar prompt). The original
commands for v2:

```bash
make compare-models MODELS="ollama/qwen2.5:3b ollama/llama3.2:3b"     # dev runs for both models
make exemplars FROM=results/models_dev_ollama-qwen2.5-3b.json          # v2 from qwen's dev failures
make learning MODEL=ollama/qwen2.5:3b                                   # held-out: v1 vs v2 -> results/learning.json
```

`results/learning_fake.json` is the fake-model run of the same pipeline: identical scores before and after
(the keyword stand-in ignores prompt wording) and +107 tokens per task, which is the cost of the exemplars.
Look only at the held-out summary, not at individual held-out failures, so the next exemplars stay blind.

### Tests

- `tests/test_leakage.py`: held-out questions, file names, document numbers and case ids never appear in
  prompts or exemplars, and the scanner catches a planted leak.
- `tests/test_fuzz.py`: Hypothesis property tests on all 7 tools (random values, wrong shapes, unknown ids) and on
  truncated, byte-flipped and random PDF/DOCX/XLSX files: always a structured `ToolResponse`, never an
  unhandled exception.
- `tests/test_hallucination.py`: a "liar" model that always answers confidently with a made-up value and a
  citation; the guards must drop invented values, invented citation ids, uncited answers and uncited findings.
- `tests/test_eval_phase2.py`: the committed recall@k numbers, v2 prompts and queries regenerate; the gate fails
  when one business rule is broken.
