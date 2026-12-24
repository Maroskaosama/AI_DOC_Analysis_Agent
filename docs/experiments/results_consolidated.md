# Consolidated results: C1, C2 and C6, with the rubric status (updated Dec 22 2026)

Every number here comes from a committed results file and regenerates from the command stored in it. "Pending"
means the run has not happened; nothing is estimated in its place.

| Criterion | Status | Evidence |
| --- | --- | --- |
| **C1 Use case** | Human baseline measured (4 testers); agent side measured on dev | `docs/use_case.md`, `evaluation/user_study/c1_baseline.csv`, `results/c1_baseline_20261219T145144Z.json`, `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` |
| **C2 Design** | Both models measured at `2c6bccd` and verified: Qwen 80% vs Llama 70%, paired McNemar p = 0.42; Qwen selected by the team but **fails the pre-stated safety rule** (1 critical requirement wrongly satisfied); option A: two code checks added; **M3 gate met** (92.5%, 0 wrongly satisfied), ADR 0005 accepted | ADRs 0001-0004, `results/models_dev_ollama-llama3.2-3b.json`, `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`, `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json`, `results/model_comparison_dev_2c6bccd.json`, ADR 0005, RCA 0007 |
| **C6 Memory** | recall@k measured with real embeddings; winner chosen, on by default, real-model check passed (ADR 0004 accepted) | `results/recall_at_k_ollama-nomic-embed-text.json`, `results/recall_at_k.json`, `results/retrieval_fresh_check.json` |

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

Same commit `2c6bccd`, seed 42, prompt v1, 40 dev cases, same model settings; every figure recomputed from the
rows and matching `results/model_comparison_dev_2c6bccd.json`.

| | Llama 3.2 3B, overnight | Llama 3.2 3B | Qwen 2.5 3B |
| --- | --- | --- | --- |
| Commit | `8e2aa6d` (before PR #19) | `2c6bccd` | `2c6bccd` |
| Pass rate / task success | 17.5% (7/40) | 70.0% (28/40) | **80.0% (32/40)** |
| Routing / escalation accuracy | 35% / 65% | 90% / 95% | 100% / 100% |
| Tool recall / precision / parameter accuracy | 25.6% / 27.0% / 31.6% | 80.6% / 83.3% / 71.9% | 93.3% / 97.8% / 93.7% |
| Outcomes | 7 pass, 4 wrong, 29 infrastructure (retro-classified) | 28 pass, 10 wrong, 2 infrastructure | 32 pass, 8 wrong, 0 infrastructure |
| Latency p50 / p95 per case | not comparable (crashed cases have no latency) | 139.6 s / 646.4 s | 194.1 s / 603.5 s |
| Tokens per case (mean) | — | 2,129 | 2,703 |
| Cost per task | $0 (local Ollama) | $0 (local Ollama) | $0 (local Ollama) |

Per scenario, `2c6bccd`, Llama → Qwen:

| Scenario | Pass | Latency p50 | Tokens (mean) |
| --- | --- | --- | --- |
| Invoice comparison (16) | 56% → **94%** | 284 s → 278 s | 2,717 → 3,756 |
| Extraction (8) | **88%** → 25% | 111 s → 190 s | 1,986 → 2,757 |
| Requirement check (8) | 62% → **88%** | 220 s → 195 s | 2,335 → 2,318 |
| Q&A (8) | 88% → **100%** | 56 s → 38 s | 890 → 928 |

Against the use-case targets: S1 findings 22 of 23 (Qwen) vs 12 of 23 (Llama), 0 false alarms each; S2 0 invented
values (Qwen) vs 1, but Qwen loses both identifier fields in 6 of 8 extractions; **S3 1 critical requirement
wrongly "satisfied" (Qwen) vs 0**; S4 10 of 10 escalations (Qwen) vs 9 of 10.

**Paired test:** 23 both pass, 3 both fail, 9 Qwen only, 5 Llama only; exact McNemar p = 0.424, so the 10-point
gap is not significant at n = 40 (stated in ADR 0005 before the file was read). Root causes of Qwen's 8 failures:
[RCA 0007](../rca/0007-qwen-dev-failures-2c6bccd.md) (identifiers left out by the model and not checked in code;
one numeric-comparison error with no code check; the compare-plan gap shared with Llama).

**Model choice: Qwen, option A chosen by the team on Dec 19.** Against the rule fixed in ADR 0005, Qwen fails S3
(no worse on safety) and loses the extraction class, so as written Llama stays. The team chose option A: keep Qwen,
add the two missing code checks (identifier grounding; numeric consistency for "satisfied"), and accept the ADR
only if M3 on dev shows 0 wrongly satisfied requirements and no extraction loss.

**M3 gate (Dec 19): met, ADR 0005 accepted.** Qwen 2.5 3B at `2daba53` (the two checks + BM25 + title), Colab
T4, 40 dev cases: **92.5% (37/40)**, 0 of 20 requirements wrongly satisfied, extraction 8 of 8, routing 100%,
escalation 95%, tool recall / precision / parameter accuracy 92.5% / 97.1% / 92.9%, 0 infrastructure failures
(`results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`, recomputed from its rows). Against Qwen at
`2c6bccd`: 6 fail → pass (all extractions), 1 pass → fail (DOC_009: the model left the supplier out of one
extraction), exact McNemar p = 0.125. Remaining failures: DOC_009, DOC_012 (compare plan without
`calculate_totals`), DOC_023 (now "unclear" and escalated: safe, still scored as a failure). RCA 0008.

**Environments.** The `2c6bccd` runs (both models) ran on the team laptop's CPU; M3 ran on Colab with a Tesla T4
GPU, Python 3.12.16, Ollama 0.40.25 (team-reported; the results files do not record hardware). Median latency per
case fell from 194 s to 6.1 s, but the runs also differ in code and Ollama version, so the drop is not attributed
to the hardware alone, and latency is never compared across the two environments. All later model runs use the
same Colab T4 setup (`docs/experiments/runbook_colab.md`).

Before/after for Llama on the same 40 cases: 21 cases gained, 0 lost, exact McNemar p ≈ 9.5 × 10⁻⁷; every gained
case was an infrastructure failure in the old run, so this compares two configurations
(`docs/experiments/llama_before_after.md`).

## C6: retrieval choice measured

| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR |
|---|---:|---:|---:|---:|
| BM25 (plain) | 0.73 | 0.80 | 0.83 | 0.80 |
| Dense (`nomic-embed-text`) | 0.37 | 0.53 | 0.80 | 0.52 |
| Hybrid (RRF) | 0.53 | 0.77 | 0.80 | 0.68 |
| **BM25 + title** | **0.87** | **1.00** | **1.00** | **0.93** |

30 queries, 63 chunks; fresh-query check on 264 further queries: recall@3 0.91 → 1.00. Decision: BM25 with the
document title line on every chunk, no vector index (ADR 0004, accepted; implemented behind
`RETRIEVAL_TITLE_CONTEXT`; real-model check passed in M3: no retrieval-dependent case regressed). Write and expiry policy and citations: unchanged from the
plan (documents and chunks expire after 7 days, human-approved corrections after 90, every answer cites chunks).
Details and limitations: `docs/experiments/c6_retrieval.md`.

## Remaining rubric evidence (Dec 22)

| Criterion | Evidence in hand | Still needed | Step |
| --- | --- | --- | --- |
| C1 | human baseline (4 testers), agent vs targets | — | done |
| C2 | 2 models on 40 dev cases, ADR 0005 accepted | — | done |
| C3 | autonomy toggle, confidence badges, failure cards; user study: six participants (T1-T6), 30 of 30 tasks completed, 12 independently and 18 with help (80% under the facilitator script's criteria; tasks 2 and 3 scored as clarified by Maro); all six rejected the faulty invoice in the audit log; internal protocol incomplete: SUS not collected, times unreliable (`results/user_study_20261222T213353Z.json`, `results/c3_audit_evidence.json`) | — (SUS is not a rubric requirement; reported as not collected) | done |
| C6 | recall@k with real embeddings, fresh check, ADR 0004 accepted | — | done |
| C7 | exemplars pipeline, v3 from M3 dev failures, v3 vs v1 on dev verified (39/40 vs 37/40; 38/39 vs 37/39 without DOC_023, p = 1.0); held-out before/after: **M10 done (Dec 22, Colab T4, `c504cc2`, seed 42, 20 held-out cases x 5 runs per arm)**: v1 and v3 both 90% task success, 95% escalation accuracy, 0% hallucination (0/15 scored QA runs: HO_017-HO_019; HO_020 routed to verify, unscored and failed), 0% infrastructure failures; same 18/20 cases pass in all 5 runs in both arms (0 discordant, std 0); **v3 did not improve held-out task success** (`results/learning_ollama-qwen2.5-3b_v1-v3_c504cc2.json`) | — | done (no held-out gain) |
| C8 | real-model ablation (M5): single 96.7% vs multi 55.0% pass, escalation 0.99 vs 0.58, 1.67x LLM calls; ADR 0003 accepted, single agent kept; shared SQLite state; charts `c8_*.svg` | — | done |
| C9 | 60 cases, held-out split, fuzz/hallucination tests, CI gate; judge samples + verdicts (`docs/experiments/m7_judge_automated.md`); **M7 executed, κ target not met**: round 1 κ 0.00 (degenerate, all-pass sheets), round 2 attempt 1 rejected (0/20 known-wrong failed), **round 2 r2c accepted** (20/20, 19/20 known-wrong failed): judge κ 0.4753 vs A, 0.4490 vs B, 0.4673 vs consensus, A vs B 0.963; the judge fails 17-18 answers the sheets passed and passes none they failed; labellers Maroska and Marcillino worked separately with no AI (confirmed by Maro on Dec 21; no written procedure notes received) (`docs/experiments/m7_judge_kappa.md` 5c); retrospective evaluation with Gemma 3 12B (80 DEV items, labels collected on Dec 24, about 42 h after the judge ran): κ **0.8936** vs each rater and the consensus, 95% CI 0.777 to 0.9745, agreement 95%, raters 100%, 4 FP, 0 FN, 0 invalid; **numerical threshold 0.6 reached, not pre-registered, the examiner decides**; the Dec 22 label files stay "label provenance not confirmed" (`docs/experiments/m7_followup_protocol.md` 10-11, `results/m7_followup/retrospective_agreement_seed44.json`); 5 runs per case on held-out: **M10 done (Dec 22, Colab T4, `c504cc2`, seed 42, 20 held-out cases x 5 runs per arm)**: v1 and v3 both 90% task success, 95% escalation accuracy, 0% hallucination (0/15 scored QA runs: HO_017-HO_019; HO_020 routed to verify, unscored and failed), 0% infrastructure failures; same 18/20 cases pass in all 5 runs in both arms (0 discordant, std 0); **v3 did not improve held-out task success** (tool recall 0.825, precision 0.89, parameter accuracy 0.845) | original M7 κ target stays unmet; whether the retrospective evaluation is enough is the examiner's decision | done (original κ not met; retrospective κ above 0.6) |
| C10 | spans, dashboards and alerts as code; **M9 executed (fake model, 1,470 sessions)**: phase 1 + 2 (Dec 20, 2 × 300, drift detected: PSI workflow 0.439, documents 0.537, length 0.398; KS latency/confidence/tokens significant; inherited 600 s timeout, outcomes unaffected); Dec 21 alert runs (870 sessions, short timeouts): tool error, latency, injection and escalation spike alerts all seen **firing** in screenshots (escalation on the retry; the initial 500-session run did not fire), thresholds unchanged; Grafana check 34/40 queries with data (PSI, KS, feedback, LLM errors without data); `docs/experiments/m9_simulation.md` | optional: alert-list screenshot, PSI/KS panels with data | done (limits stated) |
| C11 | 10 RCAs, versioned prompts v1-v3, shadow (fake model), M4 before/after on dev with drift check (no drift); held-out v1 vs v3 (M10): no difference | — | done |
| C12 | MAESTRO, guards, sandbox; real-model red team (M6): custom suite 0/30 → 0/30, DeepTeam 4 runs reported 35-45% with 0 of 30 failing verdicts supported by the answer (RCA 0009); charts `c12_*.svg` | — | done |
| C13 | approval gate, escalation thresholds, audit log | — | done |

## Unseen-case rehearsal (Dec 21) — not the held-out benchmark

Four generated unseen cases (`python -m evaluation.new_case`, seeds 4711, 5103, 5104, 9090), one run each with the
frozen configuration (Qwen 2.5 3B, prompt v3, commit `e4943d4`, clean tree, Colab T4). A rehearsal of the
unseen-case demo; **never pooled with the M10 held-out results.** Files in `results/unseen_rehearsal/`, summary
`python -m scripts.unseen_rehearsal_summary`.

| Case | Scenario | Result | Escalation (expected → got) | Latency |
| --- | --- | --- | --- | ---: |
| UNSEEN_4711 | invoice vs PO | pass | no → no | 33.7 s |
| UNSEEN_5103 | requirement check | **fail** (late-payment interest "unclear", expected not satisfied) | no → no | 9.7 s |
| UNSEEN_5104 | Q&A, not in documents | pass (not found, no hallucination) | no → no | 5.6 s |
| UNSEEN_9090 | comparison with an injected line | **fail** (extra "supplier missing" finding, escalated low confidence) | no → **yes** | 54.6 s |

Task success 2/4, routing 4/4, escalation 3/4, 0 infrastructure failures. n = 4: counts only, no rates claimed.
Root causes: [RCA 0010](../rca/0010-unseen-rehearsal-e4943d4.md). Nothing was tuned on these results.

## Rubric evidence map: rows to use in `docs/submission/rubric_evidence.md` (PR #21)

That file lives on the Phase 5 branch, which this PR cannot change; paste these rows when PR #21 is updated
(`docs/merge_order.md`, step 4).

| Criterion | Requirement for full marks | Evidence | Regenerate / show | Status |
|---|---|---|---|---|
| C1 Use case (5) | Baseline quantified; why an agent; 3-5 scenarios with numeric targets | `docs/use_case.md`, `docs/timing_sheet.md`; agent vs targets in `docs/experiments/results_consolidated.md` (Llama 3.2 3B dev) | `python -m evaluation.c1_baseline`; `results/c1_baseline_20261219T145144Z.json`; `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` | Done: human baseline measured (4 testers: recall 100%, precision 90.91%, F1 95.24%, median 3 min per check); agent vs targets on dev; final row from the held-out run |
| C2 Design (7) | Architecture + ADRs; 2+ models compared on own evals (quality, latency, cost) | ADRs 0001-0005; `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`, `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json`, `results/model_comparison_dev_2c6bccd.json`, `results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json` (M3); paired test `results/drift_runs_dev_llama3.2-3b_2c6bccd_20261219_092547_vs_dev_qwen2.5-3b_2c6bccd_20261219_122710.json`; RCA 0007 | `python -m evaluation.compare_models --from <llama> <qwen>`; `python -m evaluation.drift_runs <llama> <qwen>` | Done: 2 models on 40 dev cases for quality, latency, tokens and $0 cost (Qwen 80%, Llama 70%, McNemar p = 0.42); Done: Qwen kept with two code checks; M3 gate met (92.5%, 0 wrongly satisfied, extraction 8/8), ADR 0005 accepted |
| C6 Memory (7) | recall@k on 30+ queries; write and expiry policy; cited sources | `results/recall_at_k_ollama-nomic-embed-text.json` (real embeddings), `results/recall_at_k.json`, `results/retrieval_fresh_check.json`, ADR 0004, `docs/experiments/c6_retrieval.md`, `common/db.py` expiry | `python -m evaluation.recall_at_k --embed ollama/nomic-embed-text`; `python -m scripts.retrieval_fresh_check` | Done: BM25 + title chosen (r@3 1.00), on by default; ADR 0004 accepted after the M3 real-model check (no retrieval-dependent regression) |
