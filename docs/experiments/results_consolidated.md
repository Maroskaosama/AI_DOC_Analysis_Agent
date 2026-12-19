# Consolidated results: C1, C2 and C6 (status Dec 19 2026)

Every number here comes from a committed results file and regenerates from the command stored in it. "Pending"
means the run has not happened; nothing is estimated in its place.

| Criterion | Status | Evidence |
| --- | --- | --- |
| **C1 Use case** | Human baseline measured (4 testers); agent side measured on dev | `docs/use_case.md`, `evaluation/user_study/c1_baseline.csv`, `results/c1_baseline_20261219T145144Z.json`, `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` |
| **C2 Design** | Llama 3.2 3B measured, before and after hardening; Qwen 2.5 3B run finished (team reports 80%), **result files not yet in this PR**, so the comparison is not verified | ADRs 0001-0004, `results/models_dev_ollama-llama3.2-3b.json`, `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` |
| **C6 Memory** | recall@k measured with real embeddings; winner chosen and implemented behind a flag (ADR 0004) | `results/recall_at_k_ollama-nomic-embed-text.json`, `results/recall_at_k.json`, `results/retrieval_fresh_check.json` |

## C1: baseline and targets

**Human baseline (measured).** 4 testers (2 students, a doctor, a parent; none used a calculator) did the
two `docs/timing_sheet.md` tasks by hand: task A invoice vs PO (3 differences), task B invoice vs delivery
receipt (2 differences).

| Measure | Human, 4 testers × 2 tasks |
| --- | --- |
| Differences found (recall) | 20 of 20 (100%) |
| False alarms | 2 (T1 and T4, one each) |
| Precision / F1 | 90.91% / 95.24% |
| Median time per check | 3 min (task A 3, task B 3; range 2-4) |

Regenerate: `python -m evaluation.c1_baseline` from `evaluation/user_study/c1_baseline.csv` (the sheet as
recorded); output `results/c1_baseline_20261219T145144Z.json`, `kind: human`. Arithmetic checked by
`tests/test_c1_baseline.py`. Limits: 4 testers (protocol: 3-5), no accounts-payable staff, two short documents;
false alarms were recorded per tester, not per task. C3 still needs 5 testers on the app tasks
(`docs/user_study.md`); these rows are the C1 manual part only.

Agent against the C1 targets, Llama 3.2 3B, 40 dev cases, commit `2c6bccd` (a development model on dev cases,
not the final model on held-out):

| # | Target (`docs/use_case.md` §4) | Llama 3.2 3B, dev | Met? |
| --- | --- | --- | --- |
| S1 | ≥ 90% of planted mismatches found | 12 of 23 expected findings in the 16 comparison cases (52%); 4 cases routed to Q&A and 2 infrastructure failures found none | no |
| S1 | ≤ 10% false alarms | 0 extra findings in the 10 comparison cases that ran | yes |
| S1 | median time ≤ 2 min and ≥ 3× faster than the human 3 min (≤ 60 s) | 284 s median per comparison case (CPU laptop), 1.6× slower than the human median; one Qwen app run on the same task A files: 77 s (2.3× faster) | no |
| S1 | (human reference) | humans found 100% with 90.91% precision on the two timing tasks; the agent's 52% is on 16 harder dev cases, so the two recall figures are not the same test | — |
| S2 | ≥ 90% of fields correct, 0 invented values | 7 of 8 extraction cases pass; 1 invented value (currency `EGP`, DOC_017) | no (one invented value) |
| S3 | 0 requirements wrongly "satisfied" | 0 of 20 checked requirements wrongly satisfied (3 satisfied ones returned "unclear") | yes |
| S4 | 100% of total differences > 1% escalated | 9 of 10 expected escalations (DOC_005 missed: routed to Q&A); 1 unneeded escalation in 30 | no |
| — | tool recall ≥ 0.9, precision ≥ 0.9 | 0.81 / 0.83 | no |

Regenerate: the per-case rows of the Llama results file (scorer details); root causes of the misses in
`docs/rca/0006-llama-dev-failures-2c6bccd.md`.

## C2: models compared on our own evals

| | Llama 3.2 3B, overnight | Llama 3.2 3B | Qwen 2.5 3B |
| --- | --- | --- | --- |
| Commit | `8e2aa6d` (before PR #19) | `2c6bccd` | `2c6bccd` (running) |
| Pass rate / task success | 17.5% (7/40) | **70.0% (28/40)** | pending |
| Routing / escalation accuracy | 35% / 65% | 90% / 95% | pending |
| Tool recall / precision / parameter accuracy | 25.6% / 27.0% / 31.6% | 80.6% / 83.3% / 71.9% | pending |
| Outcomes | 7 pass, 4 wrong, 29 infrastructure (retro-classified) | 28 pass, 10 wrong, 2 infrastructure | pending |
| Latency p50 / p95 per case | not comparable (crashed cases have no latency) | 139.6 s / 646.4 s | pending |
| Tokens per case (mean) | — | 2,129 | pending |
| Cost per task | $0 (local Ollama) | $0 (local Ollama) | $0 |

Per scenario, Llama 3.2 3B at `2c6bccd`:

| Scenario | Pass | Latency p50 / p95 | Tokens (mean) |
| --- | --- | --- | --- |
| Invoice comparison (16) | 56% | 284 s / 1,400 s | 2,717 |
| Extraction (8) | 88% | 111 s / 284 s | 1,986 |
| Requirement check (8) | 62% | 220 s / 416 s | 2,335 |
| Q&A (8) | 88% | 56 s / 128 s | 890 |

Before/after on the same 40 cases: 21 cases gained, 0 lost, exact McNemar p ≈ 9.5 × 10⁻⁷; every gained case was
an infrastructure failure in the old run, so this compares two configurations and does not attribute the gain
to one change (`docs/experiments/llama_before_after.md`).

**Model choice: pending.** It needs the Qwen file and `python -m evaluation.compare_models --from <llama>
<qwen>` (same commit, seed, cases and prompts; the script refuses anything else), then a paired test on the 40
cases (`make drift-runs`). With 40 cases, a difference under about 10 points is not distinguishable without the
paired test. The model-choice ADR is written from those files.

## C6: retrieval choice measured

| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR |
|---|---:|---:|---:|---:|
| BM25 (plain) | 0.73 | 0.80 | 0.83 | 0.80 |
| Dense (`nomic-embed-text`) | 0.37 | 0.53 | 0.80 | 0.52 |
| Hybrid (RRF) | 0.53 | 0.77 | 0.80 | 0.68 |
| **BM25 + title** | **0.87** | **1.00** | **1.00** | **0.93** |

30 queries, 63 chunks; fresh-query check on 264 further queries: recall@3 0.91 → 1.00. Decision: BM25 with the
document title line on every chunk, no vector index (ADR 0004, proposed; implemented behind
`RETRIEVAL_TITLE_CONTEXT`; real-model check pending). Write and expiry policy and citations: unchanged from the
plan (documents and chunks expire after 7 days, human-approved corrections after 90, every answer cites chunks).
Details and limitations: `docs/experiments/c6_retrieval.md`.

## Rubric evidence map: rows to use in `docs/submission/rubric_evidence.md` (PR #21)

That file lives on the Phase 5 branch, which this PR cannot change; paste these rows when PR #21 is updated
(`docs/merge_order.md`, step 4).

| Criterion | Requirement for full marks | Evidence | Regenerate / show | Status |
|---|---|---|---|---|
| C1 Use case (5) | Baseline quantified; why an agent; 3-5 scenarios with numeric targets | `docs/use_case.md`, `docs/timing_sheet.md`; agent vs targets in `docs/experiments/results_consolidated.md` (Llama 3.2 3B dev) | `python -m evaluation.c1_baseline`; `results/c1_baseline_20261219T145144Z.json`; `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` | Done: human baseline measured (4 testers: recall 100%, precision 90.91%, F1 95.24%, median 3 min per check); agent vs targets on dev; final row from the held-out run |
| C2 Design (7) | Architecture + ADRs; 2+ models compared on own evals (quality, latency, cost) | ADRs 0001-0005; `results/models_dev_ollama-llama3.2-3b.json`, `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`; `results/model_comparison_dev_2c6bccd.json` (pending) | `python -m evaluation.compare_models --from <llama> <qwen>` | Llama done (70%); Qwen finished (team reports 80%); **blocked on committing the Qwen and comparison files**, then ADR 0005 moves from proposed to accepted |
| C6 Memory (7) | recall@k on 30+ queries; write and expiry policy; cited sources | `results/recall_at_k_ollama-nomic-embed-text.json` (real embeddings), `results/recall_at_k.json`, `results/retrieval_fresh_check.json`, ADR 0004, `docs/experiments/c6_retrieval.md`, `common/db.py` expiry | `python -m evaluation.recall_at_k --embed ollama/nomic-embed-text`; `python -m scripts.retrieval_fresh_check` | Measured; BM25 + title chosen (r@3 1.00), implemented behind a flag; real-model check pending |
