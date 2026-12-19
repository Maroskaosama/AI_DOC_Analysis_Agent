# Experimental report (draft)

**Status, Dec 19 2026: draft.** Both Llama 3.2 3B dev runs (overnight 17.5% and full 70%) are verified against
their committed results files; the final report quotes only numbers that
regenerate from a committed file with one command (`scripts/results_report.py` on the Phase 5 branch builds
`docs/results.md` from those files). Fake-model and simulated numbers are never presented as model performance.

## 1. Questions

| # | Question | Rubric | Status |
| --- | --- | --- | --- |
| Q1 | How well does the agent do the four workflows on the 40 dev cases with a local 3B model? | C2, C9 | Llama 3.2 3B done (verified); Qwen 2.5 3B running |
| Q2 | Which local model should the agent use (quality, latency, cost)? | C2 | waits for Qwen on the same commit |
| Q3 | Did the eval hardening and the smoke-test fixes change the outcome of a full run? | C9, C11 | yes: +21 cases, 0 worse, exact McNemar p ≈ 1e-6; attribution to one change not claimed |
| Q4 | Why do the remaining cases fail? | C11 | RCA 0006: 12 cases analysed, 3 root causes confirmed, the rest ranked hypotheses |
| Q5 | Does prompt v2 (exemplars + Reflexion lessons) help on held-out? | C7 | waits for a real-model dev run to build v2 from, then `make learning` |
| Q6 | Retrieval quality (recall@k) | C6 | done with real embeddings: BM25 + title wins (r@3 1.00); ADR 0004 proposed, implemented behind a flag |

## 2. Setup

- **Cases:** 40 dev cases (16 invoice comparison, 8 extraction, 8 requirement check, 8 Q&A), 20 held-out cases
  untouched until the final run. Case format, ground truth, scorer and eval configuration are frozen until both
  3B runs on `2c6bccd` are done.
- **Metrics** (`evaluation/README.md`): pass rate (task success and right escalation), task success, routing,
  escalation accuracy, tool recall/precision, parameter accuracy, requirement coverage, hallucination rate,
  latency p50/p95, tokens and cost per task. Every case is classified `pass`, `wrong_answer`, `infra_failure`
  or `agent_error`; **infrastructure failures count as failed cases in every headline metric**.
- **Runtime:** Ollama in Docker Compose on the team laptop, CPU only; one request and one model at a time,
  context 8192, generation capped (PR #19). Seed 42, prompt v1.
- **Reproduce:** `make compare-models MODELS="ollama/qwen2.5:3b ollama/llama3.2:3b"` or one model with
  `docs/experiments_windows.md`; resumable with `make eval-resume RUN=<run_id>`.

## 3. Results

### 3.1 Reference: the fake model (not model performance)
Deterministic keyword stand-in for CI: 32/40 dev (80%), tool recall 0.95 (`results/baseline.json`). It is the
regression gate, not a result about any model.

### 3.2 Development smoke tests (4 cases, not benchmarks)
qwen2.5:1.5b on PR #19 code: 1/4. llama3.2:3b on PR #20 code: 4/4. Used to find failure modes (RCAs 0002-0004),
never as a performance number. Details: `evaluation/README.md`.

### 3.3 Llama 3.2 3B, full dev run at `2c6bccd` (verified)

| Metric | Value |
| --- | --- |
| Pass rate / task success | **70.0% (28/40)**, 95% Wilson interval 54.6% to 81.9% |
| Pass rate without the 4 smoke-test cases the PR #20 fixes came from | 66.7% (24/36) |
| Routing accuracy | 90% |
| Escalation accuracy | 95% |
| Tool recall / precision | 80.63% / 83.25% |
| Parameter accuracy | 71.91% |
| Requirement coverage | 100% |
| Hallucination rate (Q&A) | 0% |
| Latency p50 / p95 per case | 139.6 s / 646.4 s (run: 2 h 53 min) |
| Tokens per case (mean) | 2,129 |
| Outcomes | 28 pass, 10 wrong answers, 2 infrastructure failures (1 timeout, 1 server error), 0 agent errors |
| Cost | $0 (local) |

| Scenario | Pass | Routing | Tool recall |
| --- | --- | --- | --- |
| Invoice comparison | 9/16 (56%) | 75% | 52% |
| Extraction | 7/8 (88%) | 100% | 100% |
| Requirement check | 5/8 (62%) | 100% | 100% |
| Q&A | 7/8 (88%) | 100% | 100% |

Results file: `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`. Every reported number matches the file,
and the file's summary matches a recomputation from its 40 rows (`docs/experiments/llama_before_after.md`).
Invoice comparison is the weak workflow: 7 of the 12 failures, 4 of them requests sent to Q&A.

### 3.4 Before and after: overnight run vs the current configuration (Q3)

| | Overnight run, `8e2aa6d` (before PR #19) | Full run, `2c6bccd` |
| --- | --- | --- |
| Pass rate | 17.5% (7/40), 95% CI 8.7% to 32.0% | 70.0% (28/40), 95% CI 54.6% to 81.9% |
| Outcomes | 7 pass, 4 wrong answers, 29 infrastructure failures (retro-classified from error text: 26 timeouts, 2 connection resets, 1 runner crash) | 28 pass, 10 wrong answers, 2 infrastructure failures |
| Wall time | 6 h 1 min | 2 h 53 min |

Both files are committed; same 40 cases, prompt v1, seed 42, and the same pass/fail rule. At case level: 7 pass →
pass, 21 infrastructure → pass, 6 infrastructure → wrong answer, 2 infrastructure in both, 4 wrong answers in
both, and **0 pass → fail**. Exact McNemar (paired): 0 vs 21 discordant cases, p ≈ 9.5 × 10⁻⁷.

Every gained case was one the old run could not finish, so the old 17.5% mostly measured the old harness on that
laptop. That is still a comparison of **two configurations**: the old run never produced answers for those 29
cases, and the agent code also changed (PR #20), so we do not attribute the gain to the hardening or to any
single change. The 4 persistent wrong answers (DOC_003, 005, 013 routed to Q&A; DOC_040 answer lost) are the same
failures in both runs. Full analysis and an optional ablation: `docs/experiments/llama_before_after.md`.

### 3.5 Qwen 2.5 3B, same commit — pending
Running on the team laptop. Same table as 3.3.

### 3.6 Model comparison (Q2) — pending
`python -m evaluation.compare_models --from <llama>.json <qwen>.json`: refuses runs from different commits,
seeds, cases or prompt versions, so both files must be from `2c6bccd`. Then a paired view of the cases each
model fails (`make drift-runs`), and the model-choice ADR.

### 3.7 Failure analysis (Q4)
[RCA 0006](../rca/0006-llama-dev-failures-2c6bccd.md), from the results file, the code at `2c6bccd` and 10
reproduction tests (`tests/test_rca_0006.py`):

| Root cause | Cases | Status |
| --- | --- | --- |
| The Q&A fallback for unsure routing ignores that an invoice and a PO were uploaded | DOC_003, 005, 007, 013 | mechanism confirmed; whether the model said `qa` or `compare` with low confidence is not established |
| Compare plans are not completed with `calculate_totals` (extract plans are) | DOC_012 | confirmed |
| Non-amount extracted fields are not grounded in the text (an invented currency was kept) | DOC_017 | confirmed |
| Satisfied requirements returned as `unclear` | DOC_023, 037, 038 | retrieval ruled out; model judgement vs unparseable answer not established |
| Q&A answer lost although the right chunk was retrieved | DOC_040 | retrieval ruled out; three model-side mechanisms, not established |
| Infrastructure: 300 s plan timeout; Ollama runner connection closed | DOC_011, DOC_031 | proximate cause confirmed; trigger not established (RCA 0001) |

None of the failures is a tool bug or a doubtful case. The unresolved ones share one gap: the results row keeps
the verdict but not the model's raw answer, so "the model judged" and "the model's answer could not be parsed"
look the same. No fix is applied until the Qwen run on the same commit finishes.

### 3.8 Retrieval (Q6, C6)

30 labelled queries over the 63 chunks of all 47 dev documents, real embeddings (`ollama/nomic-embed-text`):

| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR | Literal R@3 | Paraphrase R@3 |
|---|---:|---:|---:|---:|---:|---:|
| BM25 (plain) | 0.73 | 0.80 | 0.83 | 0.80 | 0.80 | 0.80 |
| Dense (`nomic-embed-text`) | 0.37 | 0.53 | 0.80 | 0.52 | 0.40 | 0.67 |
| Hybrid (RRF) | 0.53 | 0.77 | 0.80 | 0.68 | 0.73 | 0.80 |
| BM25 + title | 0.87 | 1.00 | 1.00 | 0.93 | 1.00 | 1.00 |

Verified against `results/recall_at_k_ollama-nomic-embed-text.json` and recomputed from its per-query ranks.
Every plain-BM25 miss is a page-2 chunk without the document identifier; the title line fixes all of them.
BM25 + title was designed on these queries, so a fresh-query check (264 template-generated queries not used to
design it) was added: recall@3 0.91 → 1.00, 25 misses become hits, none the other way. Decision (ADR 0004,
proposed): BM25 with the title line on every chunk, no vector index; implemented behind
`RETRIEVAL_TITLE_CONTEXT`, offline-validated, real-model check pending. Charts, limitations (30 queries, one
synthetic template, designed on the test queries, one embedding model):
`docs/experiments/c6_retrieval.md`.

### 3.9 Learning (Q5), ablation, red team
Unchanged from `evaluation/README.md` (Phase 2) and `docs/phase4_security.md`; each still needs its real-model
run. Commands for Qwen 2.5 3B: `docs/experiments/qwen_runbook_windows.md`. C1/C2/C6 together:
`docs/experiments/results_consolidated.md`.

## 4. Threats to validity

- **One run per case.** No pass^k yet. Temperature is 0, but CPU inference, context trimming and retries after timeouts can still change an answer between runs. Phase 5
  repeats the final runs.
- **40 cases.** A 95% interval is about ±13 points around 70%; two models within ~10 points are not
  distinguishable without a paired test.
- **Dev cases used for development.** Four dev cases drove the PR #20 fixes; held-out is the unbiased test.
- **Laptop CPU.** Latency is this machine's, not a server's; infrastructure failures depend on memory and load.
- **Before/after confounded** (3.4).
- **Before-run outcomes are retro-classified.** The overnight code did not record outcomes; its 29
  infrastructure failures are read off the recorded error text with today's scorer patterns.

## 5. Next steps

2. Finish Qwen 2.5 3B on `2c6bccd`; fill 3.5 and 3.6; write the model-choice ADR.
3. Run the RCA 0006 triage on the Qwen run and fill its cross-model check; then fix R2 and R3 (confirmed,
   model-independent), add raw-output capture to decide R4/R5, then R1 (new prompt version, never v1 in place).
4. Build prompt v2 from the chosen model's dev failures and run `make learning` on held-out.
