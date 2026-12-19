# Experimental report (draft)

**Status, Dec 19 2026: draft.** Both Llama 3.2 3B dev runs (overnight 17.5% and full 70%) are verified against
their committed results files; the final report quotes only numbers that
regenerate from a committed file with one command (`scripts/results_report.py` on the Phase 5 branch builds
`docs/results.md` from those files). Fake-model and simulated numbers are never presented as model performance.

## 1. Questions

| # | Question | Rubric | Status |
| --- | --- | --- | --- |
| Q0 | How long does the check take by hand, and how much do people catch? | C1 | measured: 4 testers, recall 100%, precision 90.91%, median 3 min per check |
| Q1 | How well does the agent do the four workflows on the 40 dev cases with a local 3B model? | C2, C9 | Llama 3.2 3B done (verified); Qwen 2.5 3B finished, file not yet committed |
| Q2 | Which local model should the agent use (quality, latency, cost)? | C2 | Qwen 2.5 3B selected by the team (ADR 0005, proposed); verified once its file is committed |
| Q3 | Did the eval hardening and the smoke-test fixes change the outcome of a full run? | C9, C11 | yes: +21 cases, 0 worse, exact McNemar p ≈ 1e-6; attribution to one change not claimed |
| Q4 | Why do the remaining cases fail? | C11 | RCA 0006: 12 cases analysed, 3 root causes confirmed, the rest ranked hypotheses |
| Q5 | Does prompt v2 (exemplars + Reflexion lessons) help on held-out? | C7 | waits for a real-model dev run to build v2 from, then `make learning` |
| Q6 | Retrieval quality (recall@k) | C6 | done with real embeddings: BM25 + title wins (r@3 1.00); ADR 0004 approved subject to the real-model regression check |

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

### 3.0 Human baseline (Q0, C1)

4 testers (2 students, a doctor, a parent; no calculator) did the `docs/timing_sheet.md` tasks by hand:

| Measure | Value |
| --- | --- |
| Differences found | 20 of 20 (recall 100%; task A 12/12, task B 8/8) |
| False alarms | 2 over 8 checks (precision 90.91%, F1 95.24%) |
| Median time per check | 3 min (task A 3, task B 3; range 2-4 min) |

Regenerate: `python -m evaluation.c1_baseline` → `results/c1_baseline_20261219T143439Z.json` (`kind: human`)
from `evaluation/user_study/c1_baseline.csv`. On the same task A files one Qwen app run took 77 s (2.3× faster
than the human median, `docs/use_case.md`); the Llama dev median per comparison case is 284 s on harder cases.
So the S1 target "≤ 2 min and 3× faster" is not met yet. The human check is small and clean (two documents, 3 and
2 differences, no AP staff), so it is the time to beat, not a real AP error rate.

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

### 3.5 Qwen 2.5 3B, same commit — finished, file not yet committed
The team reports 80% task success and has selected Qwen 2.5 3B. This section is filled from
`results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json` once it is committed (same table as 3.3); no Qwen number is
quoted here before then.

### 3.6 Model comparison (Q2) — decision proposed, verification pending
[ADR 0005](../adr/0005-model-selection.md) states the decision rule (quality first, then no loss on the safety
targets S2-S4, infrastructure failures and p95 latency; cost is $0 for both) before the Qwen file is read.
Paired test: on 40 matched cases a 70% → 80% gap is a net of 4 cases, and the exact McNemar p is at best 0.125
(4 gained, 0 lost), so the difference cannot be called significant at n = 40 whatever the case pattern. Commands:
`docs/experiments/runbook_windows.md`, M1-M2 (`compare_models --from`, `drift_runs`, `before_after_cases`,
`triage_failures` for RCA 0007).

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
run. Remaining experiments, prioritized: `docs/experiments/runbook_windows.md`. C1/C2/C6 together:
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

In the order of `docs/experiments/runbook_windows.md`; every system choice is made on dev data before held-out is
touched.

1. Commit the Qwen results and comparison files; fill 3.5 and 3.6; accept or revise ADR 0005; RCA 0007 with the
   cross-model check of RCA 0006 (M1-M2).
2. Decide whether the confirmed, model-independent fixes R2 and R3 go in before the freeze. If yes, they go in
   before M3, because M3 is the dev reference run on the final code.
3. ADR 0004 real-model regression check on all 40 dev cases (M3).
4. Prompt v3 from the Qwen dev failures, chosen against v1 on dev (M4). Then freeze.
5. Ablation, red team, judge kappa, user study, simulator screenshots (M5-M9).
6. After the merge: held-out v1 vs the chosen prompt, 5 runs per case; reported, never used to change a choice
   (M10).
