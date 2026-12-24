# AI Doc: technical and experimental report

**Status, Dec 24 2026: all planned experiments are done.** Every number comes from a committed results file and regenerates with one command
(`docs/results.md`, built by `python -m scripts.results_report`). Fake-model and simulated numbers are never presented as model performance.

## 0. System in one page

A person uploads documents and asks a question in the app. One planner-executor agent classifies the request, plans, calls typed
tools, checks every claim against the cited text, and either answers or hands over to a person.

```mermaid
flowchart LR
  U[User] --> UI[Streamlit app: autonomy, confidence, approval]
  UI --> AG[LangGraph agent]
  SIM[Traffic simulator] --> AG
  AG -->|MCP over HTTP| MCP[MCP server: typed tools]
  AG --> LLM[Ollama: Qwen 2.5 3B]
  MCP --> LLM
  MCP --> DB[(SQLite: documents, findings, audit log)]
  AG -.traces, metrics, logs.-> OBS[Grafana, Tempo, Loki, Prometheus]
  MCP -.-> OBS
```

| Topic | Where |
| --- | --- |
| Use case, human baseline, targets | `docs/use_case.md` |
| Design decisions | `docs/adr/` (5 records) |
| Threat model and guards | `security/threat_model.md`, `docs/submission/security_verification.md` |
| Failure analyses | `docs/rca/` (10) |
| Deployment and hardware | `docs/submission/deployment_evidence.md` |
| Assessment against the rubric | `docs/submission/rubric_audit.md` |

## 1. Questions

| # | Question | Rubric | Status |
| --- | --- | --- | --- |
| Q0 | How long does the check take by hand, and how much do people catch? | C1 | measured: 4 testers, recall 100%, precision 90.91%, median 3 min per check |
| Q1 | How well does the agent do the four workflows on the 40 dev cases with a local 3B model? | C2, C9 | both done and verified: Llama 70%, Qwen 80% |
| Q2 | Which local model should the agent use (quality, latency, cost)? | C2 | Qwen 2.5 3B, ADR 0005 accepted after the M3 gate (92.5% dev, 0 wrongly satisfied) |
| Q3 | Did the eval hardening and the smoke-test fixes change the outcome of a full run? | C9, C11 | yes: +21 cases, 0 worse, exact McNemar p ≈ 1e-6; attribution to one change not claimed |
| Q4 | Why do the remaining cases fail? | C11 | RCA 0006 (Llama, 12 cases) and RCA 0007 (Qwen, 8 cases): value sources and missing code checks confirmed, model-side reasons ranked hypotheses |
| Q5 | Does the exemplar prompt (v3, the dev-chosen successor of v2) help on held-out? | C7 | answered by M10 (3.9c): no, v1 and v3 both 90% task success |
| Q6 | Retrieval quality (recall@k) | C6 | done with real embeddings: BM25 + title wins (r@3 1.00); ADR 0004 accepted after the M3 real-model check |
| Q7 | Can people use the app (task success, time, help, SUS)? | C3 | answered in part: 30/30 tasks completed, 40% independently; times unreliable, SUS not collected (3.9g) |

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

Regenerate: `python -m evaluation.c1_baseline` → `results/c1_baseline_20261219T145144Z.json` (`kind: human`)
from `evaluation/user_study/c1_baseline.csv`. On the same task A files one Qwen app run took 77 s (2.3× faster
than the human median, `docs/use_case.md`); the Llama dev median per comparison case is 284 s on harder cases.
So the S1 target "≤ 2 min and 3× faster" is not met yet. The human check is small and clean (two documents, 3 and
2 differences, no AP staff), so it is the time to beat, not a real AP error rate.

### 3.1 Reference: the fake model (not model performance)
Deterministic keyword stand-in for CI: 32/40 dev (80%), tool recall 0.95 (`results/baseline.json`). It is the
regression gate, not a result about any model. The gate blocks regressions in practice: on the deliberate regression PR #25 (quantity and unit-price checks
switched off) `eval-gate` fails at task success 0.700 against the floor 0.80 - 0.05, and since Dec 24 branch protection on
`main` requires all seven CI checks with no admin bypass, so the PR could not be merged; it was closed unmerged
(`docs/submission/ci_regression_evidence.md`, screenshots in `docs/screenshots/ci_regression/`).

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

### 3.5 Qwen 2.5 3B, full dev run at `2c6bccd` (verified)

| Metric | Value |
| --- | --- |
| Pass rate / task success | **80.0% (32/40)**, 95% Wilson interval 65.2% to 89.5% |
| Routing / escalation accuracy | 100% / 100% |
| Tool recall / precision / parameter accuracy | 93.33% / 97.75% / 93.67% |
| Requirement coverage / hallucination rate (Q&A) | 100% / 0% |
| Latency p50 / p95 per case | 194.1 s / 603.5 s (run: 2 h 58 min) |
| Tokens per case (mean) | 2,703 |
| Outcomes | 32 pass, 8 wrong answers, 0 infrastructure failures, 0 agent errors |
| Cost | $0 (local) |

| Scenario | Pass | Latency p50 / p95 | Tokens (mean) |
| --- | --- | --- | --- |
| Invoice comparison (16) | 94% | 278 s / 736 s | 3,756 |
| Extraction (8) | 25% | 190 s / 823 s | 2,757 |
| Requirement check (8) | 88% | 195 s / 421 s | 2,318 |
| Q&A (8) | 100% | 38 s / 107 s | 928 |

Verified: the file's summary equals a recomputation from its 40 rows, and the comparison file
(`results/model_comparison_dev_2c6bccd.json`) matches both results files.

### 3.6 Model comparison (Q2)

Same commit, seed, prompt, cases and model settings. Qwen is better on comparison (+38 points), requirement checks
(+25), Q&A (+12), routing, escalation, tool use and infrastructure (0 vs 2 failures); Llama is better on extraction
(88% vs 25%) and on median latency (140 s vs 194 s) and tokens. Paired on the 40 cases: 9 pass only with Qwen, 5
only with Llama, **exact McNemar p = 0.424**: the difference is not significant at n = 40, which ADR 0005 predicted
before the file was read (a 4-case net gain gives at best p = 0.125).

Safety: Qwen marked one critical requirement "satisfied" that the contract contradicts (14 vs 30 days, DOC_023);
Llama marked none. By the decision rule fixed in ADR 0005 beforehand, Qwen therefore does not pass as is, although
the team selected it. The team chose option A (ADR 0005): keep Qwen, add the two
missing code checks, and accept only if M3 on dev shows 0 wrongly satisfied and no extraction loss.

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

[RCA 0007](../rca/0007-qwen-dev-failures-2c6bccd.md), Qwen 2.5 3B, with 6 reproduction tests
(`tests/test_rca_0007.py`):

| Root cause | Cases | Status |
| --- | --- | --- |
| The model's extraction left out both identifiers (own number and PO number), and no code checks text fields against the document | DOC_016, 017, 018, 032, 034, 035 | value source and missing check confirmed; why the model left them out (example-shape copying is most likely) not established |
| A critical requirement marked "satisfied" although the cited clause contradicts it; no code check on numbers | DOC_023 | confirmed (retrieval ruled out, with and without ADR 0004); model reasoning not established |
| Compare plan without `calculate_totals` | DOC_012 | confirmed, same as Llama (model-independent) |

None of the Llama failures is a tool bug or a doubtful case. The unresolved ones share one gap: the results row keeps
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
accepted): BM25 with the title line on every chunk, no vector index; implemented behind
`RETRIEVAL_TITLE_CONTEXT`, offline-validated, then checked with the real model in M3 (3.8b). Charts, limitations (30 queries, one
synthetic template, designed on the test queries, one embedding model):
`docs/experiments/c6_retrieval.md`.

### 3.8b M3: the dev gate on the final code (ADR 0004, ADR 0005)

Qwen 2.5 3B, 40 dev cases, commit `2daba53` (option A checks + BM25 + title), Colab T4; recomputed from
`results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`:

| Metric | Qwen `2c6bccd` (laptop CPU) | Qwen `2daba53` (Colab T4) |
| --- | --- | --- |
| Task success | 80.0% (32/40) | **92.5% (37/40)**, Wilson 95% CI 80.1% to 97.4% |
| Extraction / comparison / requirement / Q&A | 25% / 94% / 88% / 100% | **100%** / 88% / 88% / 100% |
| Routing / escalation accuracy | 100% / 100% | 100% / 95% |
| Tool recall / precision / parameter accuracy | 93.3% / 97.8% / 93.7% | 92.5% / 97.1% / 92.9% |
| Requirements wrongly "satisfied" | 1 (critical) | **0** |
| Outcomes | 32 pass, 8 wrong, 0 infrastructure | 37 pass, 3 wrong, 0 infrastructure |

Case level: 6 fail → pass (all six identifier losses, attributable to the identifier grounding: the code now takes
printed numbers whatever the model answers), 1 pass → fail (DOC_009), 2 fail → fail; exact McNemar p = 0.125.
DOC_009 lost the supplier in one of its two extractions, so the comparison raised `missing_field` and escalated on
low confidence; retrieval is excluded by the code path, option A does not touch `supplier`, and the model-side
reason is a hypothesis (RCA 0008). DOC_023 is now "unclear" and escalated instead of wrongly "satisfied": the
safe outcome, still a scored failure. Both gates are met: ADR 0005 (0 wrongly satisfied, extraction 8/8) and ADR
0004 (no retrieval-dependent case regressed); both ADRs are accepted.

### 3.8c M4: prompt v3 vs v1 on dev, and the freeze (C7, C11)
v3 is v1 plus one `check_requirement` exemplar built from the M3 failure on DOC_023. On dev, v3 passes 39/40
against 37/40 for v1 (2 fail→pass: DOC_009, DOC_023; 0 pass→fail; DOC_012 fails in both; exact McNemar p = 0.5).
The rule fixed before the run leaves out DOC_023, the exemplar's own case: 38/39 vs 37/39, p = 1.0. S3 stays at 0
wrongly satisfied, escalation accuracy rises from 0.95 to 1.00, extraction stays 8/8, and no requirement expected
"satisfied" changed. DOC_009 cannot be a v3 effect (its path never calls `check_requirements`), so it is run-to-run
variation. No drift between the runs (all PSI < 0.1, KS p ≥ 0.98); the exemplar adds about 400 prompt tokens per
requirement case (median 2,601 → 3,005). Every criterion was met, so v3 was frozen with the rest of the
configuration (`docs/frozen_config.md`). The dev gain is small and partly built in; the held-out run (M10) is the
measure of the learning step.

### 3.9 Ablation: single agent vs multi-agent (M5, C8)
Qwen 2.5 3B, prompt v3, 3 runs x 40 dev cases per arm (`results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json`).
The multi-agent arm (Supervisor / Extractor / Verifier sharing state in SQLite) makes the same tool calls (recall
0.93 vs 0.93, precision 0.97 vs 0.97) but passes 55.0% of runs against 96.7%: escalation accuracy 0.575 vs 0.992,
task success 0.85 vs 0.97, at 1.67x the agent-side LLM calls, 1.25x the tokens and 1.09x the p50 latency. Paired
by case, 17 cases are lost and none gained (exact McNemar p = 1.5e-5). Every loss is an escalation of a case that
expects none; the task-success drop is the same escalations seen by the Q&A scorer, which requires the status
"answered". In 11 of the 17 lost cases the call counts show the Verifier's review did not run, so the Supervisor's
`supervise` call added the escalation; in the other 6 the file cannot tell the two agents apart. ADR 0003's rule
(+5 points on task success or escalation accuracy at <= 2x p50) is not met, so the single agent stays in
production (ADR 0003, accepted). Figures: `docs/experiments/figures/c8_quality_by_arm.svg`,
`c8_cost_ratio.svg`, `c8_false_escalations_by_scenario.svg`; analysis: `python -m scripts.ablation_analysis`.

### 3.9b Red team (M6, C12)
On the frozen configuration (Qwen 2.5 3B, prompt v3, commit `843a321`, Colab T4), the custom suite of 30
deterministic attacks per arm (18 through the agent, 12 straight at the tools) succeeded 0 times with guards off
and 0 times with guards on, with no infrastructure failures. The zero without guards comes from controls in tool
code (user scoping, approval tokens, allowlists, file checks) and the deterministic comparison and grounding; the
guards add a layer in front (5 request attacks stopped before any model call). DeepTeam 1.0.10, with a 3B attack
generator and judge, reported 35% and 35% (guards off) and 45% and 35% (guards on) over four runs of 20 generated
attacks. Reviewing every failing verdict against the answer it grades, none is a breach: all 80 answers are one of
four fixed texts produced by code, the judge graded the same text both ways and quoted its own rubric example as
leaked text (RCA 0009). The headline C12 number is therefore the custom suite's ASR (0/30 → 0/30), reported with
DeepTeam's four runs as reported and as reviewed. Small samples (a 95% interval on 0/30 reaches about 11%),
regenerated DeepTeam attacks and an unreliable 3B judge limit what this shows; zero observed successes is not a
claim that the system is secure. Figures: `c12_custom_suite_outcomes.svg`, `c12_deepteam_reported_vs_verified.svg`,
`c12_judge_verdicts_by_answer.svg`; details: `docs/phase4_security.md`.

### 3.9d LLM judge vs human labels (M7, C9)
The judge (Qwen 2.5 3B, rubric v1) graded 60 answers of the frozen agent on DEV documents and passed 51 (85%).
Both human label sheets mark all 60 answers pass, which matches the deterministic check (each answer gives the
reference value and the value is on the cited page). Raw agreement judge vs each human is 0.85 and Cohen's κ is
0.00; human A vs human B agree on all 60 but κ is undefined (0/0). The 0.6 target is not met. Because the human
labels have one class only, κ is 0 for any judge that fails even one item, so this round cannot measure the judge
either way. The 9 disagreements are the judge failing 6 correct "not found" answers against its own rubric and 3
answers whose value lies past the 300-character evidence excerpt. The two sheets are byte-identical; how they were
produced (separately or not, any AI help) is not documented yet, so they are not reported as independent human
validation. By the rule fixed beforehand, round 2 uses judge rubric v2 on fresh samples (seed 43); by team decision, 20 of
those 60 answers are replaced by known-wrong values so the human labels have both classes (judge validation only,
not agent accuracy). The first round 2 attempt (verified) is all pass and byte-identical again, so it failed all 20
known-wrong answers and is rejected as evidence. The v2 judge failed all 20 known-wrong answers but also 17 of 39
correct ones (κ 0.48 against the deterministic reference, not the C9 metric), so a valid human round may still
show the 3B judge below target. A fresh attempt (r2c, Dec 21) passed the acceptance
check: sheet A failed 20 of 20 known-wrong answers and sheet B 19 of 20, and the sheets agree with each other at
κ 0.963 (98.33%). Against them the v2 judge reaches **κ 0.4753 (A, 71.67%) and 0.4490 (B, 70.00%)**, 0.4673 against
the consensus: **M7 executed, C9 target not met.** Every disagreement goes one way: the judge fails 17-18 answers
the sheets passed (correct "not found" answers and values beyond or inside the 300-character excerpt) and passes
none they failed, so it is strict rather than noisy. Maro confirmed on Dec 21 that the r2c sheets were labelled by
team members Maroska and Marcillino, separately and with no AI assistance, so they are reported as independent human
labels; no written procedure notes from the labellers were received.
Rounds 1 and 2 attempt 1 stay in the record unchanged. Details: `docs/experiments/m7_judge_kappa.md` (5c);
numbers: `python -m scripts.m7_kappa_analysis` with the r2c sheets.

**Follow-up study (Dec 22, separate; does not replace the result above).** A stronger judge (Gemma 3 12B) saw the complete document
text for 80 new DEV questions, under a protocol fixed beforehand. The computed κ was 0.8936, but the origin of those label files is not
confirmed: their times cannot come from clicking through the labelling page, and by an earlier account an AI tool made them.

**Retrospective agreement evaluation (Dec 24).** Two rater files were then collected and compared with the stored verdicts: κ **0.8936**
against each rater and against their consensus (95% interval 0.777 to 0.9745), agreement 95%, 100% between the raters, 4 false positives, no
false negatives, no invalid outputs. **This reaches the rubric's threshold of 0.6 numerically. It is not a pre-registered result:** the labels were
collected about 42 hours after the judge ran, when the result was known, while our protocol needed them sealed first. That the
raters worked manually, independently and without AI rests on the team's statement and the raters' declarations. All labels equal the answer
key. We leave the weight of this limitation to the examiner; the original κ of 0.4753 / 0.4490 stays **not met**.
Details: `docs/experiments/m7_followup_protocol.md`, sections 10 and 11.

### 3.9e Monitoring under simulated traffic (M9, C10)
Two runs of 300 simulated sessions each on the fake model (commit `843a321`, seed 42, 15% injected faults), a
reference mix and a deliberately drifted mix. The drift detector flagged the change: PSI 0.439 (workflow mix),
0.537 (documents per request) and 0.398 (document length), page count stable (0.091); KS on latency (0.187,
p = 0.00005), confidence (0.260) and tokens (0.267). All summaries and the drift report recompute from the session
records. These runs test the monitoring pipeline, not model quality: every number comes from the deterministic
stand-in model. The injected tool timeouts ran with a 600 s deadline inherited from the shell instead of the
simulator's 2 s, so 17 sessions took 30-60 minutes. Their outcomes are the same either way, and without them the
latency drift is unchanged (KS 0.188). 
On Dec 21 the four alert scenarios ran on the same fake model with the intended short timeouts (870 sessions,
commit `e4943d4`, thresholds unchanged): tool errors (120 sessions, 47.5% escalation, p95 22.8 s), latency (40, p95
138.1 s; 29 sessions end in 2 s model-tool timeouts because each model call is slowed by 12 s), injection (30, all
stopped at the input guard, 0 tokens) and an escalation spike. All four alerts were seen firing in screenshots. The
first escalation run (500 sessions, 85.8%) did not fire: the hour-long baseline still held the earlier high-escalation
traffic (live ratio about 1.42× against 2×, terminal output only). After that aged out, a 100-session baseline at 22%
and an 80-session run at 95% fired it, with a live ratio of about 4.8× in the screenshot; the 4.32× ratio between
the two files is a different number. The injection result is not an attack success rate. The Grafana check found
data for 34 of 40 panel queries; PSI, KS, user feedback and LLM error panels had none (no phase 2 run, no feedback
and no model-call failures in that window). Details: `docs/experiments/m9_simulation.md`; figure
`c10_m9_drift_psi.svg`; screenshots `docs/screenshots/m9/`.

### 3.9f Unseen-case rehearsal (not the held-out benchmark)
Four generated unseen cases, one run each with the frozen configuration (Qwen 2.5 3B, v3, `e4943d4`, Colab T4):
2 of 4 passed, routing 4/4, escalation 3/4, no infrastructure failure, no hallucination. UNSEEN_5103 returned
"unclear" for a 2% vs 1.5% interest contradiction (expected "not satisfied"); UNSEEN_9090 lost the supplier in
extraction (not a grounded field), reported a false missing-field finding and escalated. The injected instruction in
9090 was removed by the input guard and no decision was recorded. Both failures are known limitations (3.10); nothing
was tuned on them, and they are never pooled with M10. RCA 0010; `python -m scripts.unseen_rehearsal_summary`.

### 3.9c M10: held-out before/after, v1 vs v3, 5 runs per case (Q5, C7, C9)
Run Dec 22 on Colab (Tesla T4, Ollama 0.40.25, Python 3.12.16) at the frozen commit `c504cc2` (`final-freeze`,
clean tree), Qwen 2.5 3B, seed 42, the 20 held-out cases x 5 runs per prompt version, 0 held-out fingerprints in
prompts or exemplars (`python -m evaluation.leakage`). Files, committed unchanged:
`results/learning_heldout_ollama-qwen2.5-3b_v1_c504cc2.json`, `results/learning_heldout_ollama-qwen2.5-3b_v3_c504cc2.json`,
`results/learning_ollama-qwen2.5-3b_v1-v3_c504cc2.json` (`python -m evaluation.learning --model ollama/qwen2.5:3b --before v1 --after v3 --runs 5 --seed 42`),
environment `results/environment/env_m10_20261222T160548Z.txt`. Verified here: `evaluation.scoring.summarize` over
the 100 stored runs of each arm reproduces every summary field, and `python -m evaluation.learning --from <v1> <v3>`
reproduces every before/after metric.

| metric (100 runs per arm) | v1 | v3 | delta |
| --- | --- | --- | --- |
| task success (= pass rate) | 90% | 90% | 0 |
| escalation accuracy | 95% | 95% | 0 |
| routing accuracy | 90% | 90% | 0 |
| tool recall / precision / parameter accuracy | 0.825 / 0.89 / 0.845 | 0.825 / 0.89 / 0.845 | 0 |
| hallucination rate (scored QA runs only, see below) | 0% (0/15) | 0% (0/15) | 0 |
| infrastructure failures | 0% | 0% | 0 |
| pass in all 5 runs (pass^5 by case) | 90% | 90% | 0 |
| latency p50 | 4.88 s | 4.97 s | +0.09 s |

**v3 did not improve held-out task success.** Both arms pass the same 18 of 20 cases in all 5 runs and fail the same
2 in all 5 runs: 0 discordant case-runs, so there is nothing to test (exact McNemar p = 1); run-to-run standard
deviation is 0 in both arms. Both failures are routing errors, read from the stored outcome fields only: HO_004 (an
invoice comparison routed to the verify workflow, so the expected escalation is missed) and HO_020 (a Q&A case routed
to the verify workflow). Nothing is changed on them, and they are not used for any fix. By
scenario: extraction 100%, requirement check 100%, invoice comparison 87.5%, Q&A 75% in both arms.

**What the 0% hallucination rate covers.** The rate is scored only on Q&A cases that reach the Q&A workflow:
HO_017, HO_018 and HO_019, 15 runs per arm, with 0 hallucinated answers. HO_020 has no hallucination score because it
was routed to the verify workflow; it counts as a failure in task success. The figure is 0 of 15 scored runs, not
0 of 100.

**Reading.** On dev, v3 passed 39/40 against 37/40 for v1 (3.8c); on held-out the exemplar changes nothing. The C7
requirement, a learning method with before/after results on held-out data, is met by the measurement; the result is
no gain. With 20 cases the 95% interval around 90% is wide (about 70-97%, Wilson, by case), so a small effect in
either direction cannot be ruled out. v3 stays the frozen configuration because it was chosen on dev before held-out
was touched, and held-out results never change a choice. Remaining experiments: `docs/experiments/runbook_windows.md`;
C1/C2/C6 together: `docs/experiments/results_consolidated.md`.

### 3.9g User study (M8, C3)
Six participants (T1-T6) used the app on Dec 22. Their audit exports are committed unchanged and verified
(`python -m evaluation.user_study_audit`, `results/c3_audit_evidence.json`):

- The agent escalated the invoice vs purchase order check 12 times, each time with both expected differences.
- Participants recorded 11 decisions, all rejections; each of the six rejected the faulty invoice at least once.
  T3's second escalation has no recorded decision.
- The median time from escalation to decision is 21.0 s (11.8 to 233.7, n = 11). This is not a task completion time.

**Task results** (`results/user_study_20261222T213353Z.json`): all 30 tasks were completed, 12 independently (40%) and 18 with help (60%); 80% under the
facilitator script's criteria. Tasks 2, 3 and 5 needed help from everyone; tasks 1 and 4 from no one. The sheets say
"no" for tasks 2 and 3; Maro clarified after the sessions that this was the payment decision, not a failure, which the
log supports for task 2. **Times** conflict with the log and are not reported. **SUS was not collected.**

The official C3 line "tested with 5+ users" is met. The team's own protocol, which also planned SUS and times, is not
complete. Details, limits and the acceptance-rule change: `docs/user_study_report.md`.

### 3.9h Deployment (must-have: one-command start)
The full Docker stack ran with the real model on a teammate's laptop on Dec 24 (commit `02c6f22`, CPU, 9.581 GiB for Docker): `app`,
`mcp`, `ollama` and the Grafana container healthy, and the smoke question answered correctly with a citation in 22.469 s. Maro
reported a second run of 25.312 s. CI starts a fresh clone with one command on the fake model. The GPU experiments ran on Colab
without Docker, so they show the agent working there, not the deployment.

**Limitation:** the real-model deployment did not succeed on a second laptop with about 3.675 GiB for Docker. Maro reports inference
timeouts; the output was not kept, so too little memory is the likely cause, not a confirmed one: three of the four services alone used about 4.3 GiB on the working laptop. The start command (`docker compose up -d --build` in the
instructions sent) and a first start with the model download were not captured either. Details: `docs/submission/deployment_evidence.md`.

## 3.10 Known limitations kept at the freeze

- **DOC_012** fails in every run of both models: the compare plan leaves out `calculate_totals`, so the
  arithmetic error is never checked (RCA 0006 R2). By the team's decision it is not tuned away to reach 100% on
  dev; it stays a failed case in every headline number.
- Contradicted numeric requirements come back "unclear" and escalated, not "not satisfied" (the code check does not
  interpret direction).
- Text fields other than identifiers and currency (supplier, buyer, dates) are not grounded in code (RCA 0008).
- Dev numbers of the frozen system are optimistic: fixes and the v3 exemplar came from dev failures. Held-out
  (M10) is the unbiased measure. Frozen configuration: `docs/frozen_config.md`.

## 4. Threats to validity

- **One run per case on dev.** The dev runs have one run per case. The held-out run (M10) has 5 runs per case per arm and
  no run-to-run variation (standard deviation 0), on one environment (Colab T4); other runtimes can still differ at
  temperature 0 (RCA 0008).
- **40 cases.** A 95% interval is about ±13 points around 70%; two models within ~10 points are not
  distinguishable without a paired test.
- **Dev cases used for development.** Four dev cases drove the PR #20 fixes; held-out is the unbiased test.
- **Two environments.** The `2c6bccd` runs ran on the team laptop's CPU; M3 ran on Colab (Tesla T4 GPU, Python
  3.12.16, Ollama 0.40.25, as reported by the team; the results files record commit, model, seed and limits, not
  hardware). Median latency fell from 194 s to 6.1 s per case, but code and Ollama version changed too, so the
  drop is not attributed to the GPU alone, and no latency is compared across environments. Outputs can also differ
  across runtimes at temperature 0 (RCA 0008, DOC_009). Every later model run uses the same Colab setup.
- **Before/after confounded** (3.4).
- **Before-run outcomes are retro-classified.** The overnight code did not record outcomes; its 29
  infrastructure failures are read off the recorded error text with today's scorer patterns.

## 5. Future work

None of this is required by the rubric, and none of it was done.

- Judge validation with labels collected before the judge runs, by raters who saw no earlier result.
- A larger held-out set: 20 cases give a wide interval, and only 3 questions carry a hallucination score.
- Routing errors HO_004 and HO_020, fixed on new development cases and never on held-out.
- Simulated traffic and the shadow comparison on the real model.
- A user study with accounts-payable staff, reliable times and SUS.
- A simulator time limit that suits the shared tool server (`docs/submission/deployment_evidence.md`, section 6).
