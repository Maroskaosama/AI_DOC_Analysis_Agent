# Llama 3.2 3B, full dev run: before and after (Dec 19 2026)

**Status:** both runs are verified against their committed results files, and the case-level comparison and the
exact McNemar test are done. Nothing here is a model comparison (that waits for the Qwen 2.5 3B run on the same
commit).

## What is compared

| | Before | After |
| --- | --- | --- |
| Run | `models_dev_ollama-llama3.2-3b`, overnight Dec 18-19 | `dev_llama3.2-3b_2c6bccd_20261219_092547`, Dec 19 |
| Results file | `results/models_dev_ollama-llama3.2-3b.json`, committed unchanged (sha256 `de0fa0874fb176f82b1f1746cb625720f1f899795f035dbb8cf9acc9208e110c`) | `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`, committed unchanged (sha256 `5f2557f35c9b99226eeafd3b75162911cb28f8d11ae3d32cfb9e9dd2387d5618`) |
| Model | `ollama/llama3.2:3b` | `ollama/llama3.2:3b` |
| Code | `8e2aa6d` (main before PR #19), clean tree | `2c6bccd` (PR #19 + PR #20 on top), clean tree |
| Cases, prompts, seed | the same 40 dev cases, prompt v1, seed 42, 1 run per case | same |
| Model-call bounds | timeout 300 s; no generation cap, no fixed context, no readiness check | `max_tokens` 1024, `num_ctx` 8192, timeout 300 s, 1 retry |
| Hardware | team laptop, CPU; wall time 21,633 s (6 h 1 min) | team laptop, CPU; wall time 10,381 s (2 h 53 min) |

**This compares two configurations, not the effect of one change.** Between the two runs the code changed in
two ways that both touch the score:

1. **Harness hardening (PR #19):** bounded generation and context, Ollama limited to one request and one model,
   readiness check and retry, checkpoint/resume, failure classification. This changes whether the model server
   survives the run, not what the agent answers.
2. **Agent fixes from the smoke tests (PR #20):** amounts grounded in the document text, repetition loops
   retried and then read with the deterministic rules, requirement checks forced to cover every listed
   requirement. These change what the agent answers.

Between the two commits the dataset and the prompts did not change, and the scorer's pass/fail rule did not
change either (PR #19 only added the outcome fields and requirement coverage), so the two pass columns are
scored the same way. Machine state may differ. So the gain below is the gain of the **current configuration over the old one**,
not evidence that the hardening alone caused it.

The PR #20 fixes were found on four dev cases (DOC_001, DOC_016, DOC_020, DOC_025), which are part of these 40
and all passed. On the other 36 cases the pass rate is **24/36 = 66.7%**, the fairer number for how the fixes
generalise; the held-out run is the unbiased one.

## Metrics verified against the results file

Every number the team reported matches the file's summary, and the summary matches a recomputation from the 40
case rows (`evaluation.scoring.summarize`).

| Metric | Reported | In the file | Recomputed from rows |
| --- | --- | --- | --- |
| Task success / pass rate | 70% (28/40) | 0.70 / 0.70, 28 rows pass | 0.70 |
| Routing accuracy | 90% | 0.90 | 0.90 (4 misses: DOC_003, 005, 007, 013) |
| Escalation accuracy | 95% | 0.95 | 0.95 (2 misses: DOC_005, DOC_037) |
| Tool recall | 80.63% | 0.8063 | 0.8063 |
| Tool precision | 83.25% | 0.8325 | 0.8325 |
| Parameter accuracy | 71.91% | 0.7191 | 0.7191 |
| Requirement coverage | 100% | 1.0 | 1.0 |
| Median latency | 139.557 s | 139.557 | 139.557 |
| P95 latency | 646.35 s | 646.35 | 646.35 |
| Wrong answers / infra failures / agent errors | 10 / 2 / 0 | 10 / 2 / 0 | 10 / 2 / 0 |

Not reported but in the file: hallucination rate 0.0 (Q&A), tokens per case 2,129 (mean), cost $0, plan source
20 model / 18 template / 2 none, infrastructure failures by kind: 1 timeout, 1 server error,
`pass_rate_when_infra_ok` 73.7% (diagnostic only, never the score).

### By scenario (after)

| Scenario | Pass | Routing | Tool recall | Latency p50 | Failed cases |
| --- | --- | --- | --- | --- | --- |
| Invoice comparison | 9/16 (56%) | 75% | 52% | 284 s | DOC_003, 005, 007, 013 (routed to Q&A), DOC_012 (no arithmetic check), DOC_011, DOC_031 (infrastructure) |
| Extraction | 7/8 (88%) | 100% | 100% | 111 s | DOC_017 (invented currency) |
| Requirement check | 5/8 (62%) | 100% | 100% | 220 s | DOC_023, 037, 038 (satisfied read as unclear) |
| Q&A | 7/8 (88%) | 100% | 100% | 56 s | DOC_040 (answer lost) |

Invoice comparison holds 7 of the 12 failures and both infrastructure failures; root causes in
[RCA 0006](../rca/0006-llama-dev-failures-2c6bccd.md).

Latency: the slow tail is mostly failures and comparisons. The two longest cases are DOC_031 (1,747 s,
infrastructure) and DOC_008 (1,284 s, a pass); DOC_011 (613 s) is the third. The case latencies add up to the
wall time, so there were no pauses between cases.

## Before vs after

| | Before (verified) | After (verified) | Change |
| --- | --- | --- | --- |
| Pass rate / task success | 17.5% (7/40), 95% Wilson 8.7%–32.0% | 70.0% (28/40), 95% Wilson 54.6%–81.9% | +52.5 points, +21 cases |
| Routing accuracy | 35% | 90% | |
| Escalation accuracy | 65% | 95% | |
| Tool recall / precision | 25.6% / 27.0% | 80.6% / 83.3% | |
| Parameter accuracy | 31.6% | 71.9% | |
| Plan source (model / template / none) | 10 / 6 / 24 | 20 / 18 / 2 | |
| Outcomes | 7 pass, 4 wrong answers, 29 infrastructure failures (retro-classified, see below) | 28 pass, 10 wrong answers, 2 infrastructure failures (recorded) | |
| Pass rate on cases the server could serve (diagnostic only) | 63.6% (7/11) | 73.7% (28/38) | |
| Latency p50 / p95 | 465 s / 1,312 s, **over the 17 cases that did not crash only** | 140 s / 646 s, all 40 cases | not comparable |

The before-run's routing, tool and escalation numbers are low mostly because 23 cases crashed before routing or
planning; they are not a measure of the old agent's routing.

**Retro-classification of the before-run.** That code did not record outcomes. `scripts/before_after_cases.py`
classifies its failures from the recorded status and error text with the patterns the scorer uses today: 26
timeouts (20 crashed cases with "Read timed out … 300 s", 6 extractions with `extract_fields: timeout`), 2
connection resets (`APIConnectionError … [WinError 10054] An existing connection was forcibly closed by the remote
host`, DOC_015, DOC_018) and 1 model-runner crash (`InternalServerError … unexpected EOF`, DOC_030): 29
infrastructure failures. The other 4 failures were wrong answers.

### Case level

`python -m scripts.before_after_cases results/models_dev_ollama-llama3.2-3b.json results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`
(table per case: [`docs/rca/evidence/…_cases.md`](../rca/evidence/models_dev_ollama-llama3.2-3b_vs_dev_llama3.2-3b_2c6bccd_20261219_092547_cases.md)).

| Before → after | Cases | Which |
| --- | --- | --- |
| pass → pass | 7 | DOC_001, 002, 004, 006, 027, 028, 029 |
| infrastructure → pass | 21 | DOC_008, 009, 010, 014, 015, 016, 018, 019, 020, 021, 022, 024, 025, 026, 030, 032, 033, 034, 035, 036, 039 |
| infrastructure → wrong answer | 6 | DOC_007, 012, 017, 023, 037, 038 |
| infrastructure → infrastructure | 2 | DOC_011, 031 |
| wrong answer → wrong answer | 4 | DOC_003, 005, 013, 040 |
| pass → fail | **0** | |

**Exact McNemar test** (paired, same 40 cases): 0 cases passed only before, 21 passed only after; two-sided
p = 2 × 0.5^21 ≈ 9.5 × 10⁻⁷ (`make drift-runs` prints it rounded to 1e-06 and writes
`results/drift_runs_models_dev_ollama-llama3.2-3b_vs_dev_llama3.2-3b_2c6bccd_20261219_092547.json`, which also
holds PSI/KS: outcome, workflow, status and plan source all drift, PSI > 1.7; latency KS p = 0.0005). The
improvement is significant, and no case got worse.

What the case level says, and does not say:

- **Every gained case was a case the old run could not finish.** All 21 new passes were infrastructure failures
  before; none of the 4 old wrong answers was fixed. So the old run's 17.5% mainly measured the old harness on
  that laptop, not the agent's answers.
- That does **not** attribute the gain to the hardening. The old run never produced an answer for those 29 cases,
  so whether the old agent code (without the PR #20 fixes) would have passed them is unknown. Some gained cases
  match a PR #20 fix (DOC_016 repetition loop, DOC_020 requirement coverage), and those are among the 4
  smoke-test cases the fixes were tuned on.
- **The 4 persistent wrong answers are the same failures in both runs:** DOC_003, DOC_005 and DOC_013 were routed
  to Q&A in both runs (RCA 0006 R1, so it is not a regression of the new code), and DOC_040 returned not found with
  no error in both runs (R5).
- The 6 old infrastructure failures that are now wrong answers (DOC_007, 012, 017, 023, 037, 038) are the
  failures the new run exposed once the cases ran to the end; their causes are RCA 0006 R1-R4.

None of this says which code change caused the gain; only the three-arm ablation below would.

## What the after-run says about RCA 0001 (overnight run)

- The old run had 29 infrastructure failures, the new one 2 (a 300 s plan timeout and an Ollama server error). That is consistent with the PR #19 bounds
  having removed the conditions in which the server failed. It does **not** confirm memory pressure (H1): no
  memory log was taken in either run.
- The old file shows no "connection refused": its connection errors are resets (WinError 10054) and one model
  runner crash ("unexpected EOF"). Host sleep between cases (H4) is rejected for the new run. Details in RCA 0001.

## What would attribute the gain (optional, after Qwen)

| Arm | Harness (PR #19) | Agent fixes (PR #20) | Commit |
| --- | --- | --- | --- |
| A | no | no | the overnight run's commit (re-run, not the old file) |
| B | yes | no | `0ad3666` (main after PR #19, before PR #20) |
| C | yes | yes | `2c6bccd` (this run) |

B vs A isolates the harness, C vs B the agent fixes, each with `make drift-runs` (exact McNemar). Arm A already
exists as the before-run, but a re-run on the same day and machine would remove the machine-state confound.
This costs one or two more ~3-hour CPU runs, so it is worth doing only if the report needs to say what caused the
gain.

## Regenerate

```bash
python -c "import json,sys; s=json.load(open(sys.argv[1]))['summary']; print({k: s.get(k) for k in ('pass_rate','task_success','routing_accuracy','escalation_accuracy','tool_recall','tool_precision','param_accuracy','requirement_coverage','latency_p50_s','latency_p95_s','outcomes','infra_failures_by_kind','pass_rate_when_infra_ok')})" results/dev_llama3.2-3b_2c6bccd_20261219_092547.json
make triage RUN=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json   # refuses to overwrite the committed evidence file
python -m scripts.before_after_cases results/models_dev_ollama-llama3.2-3b.json results/dev_llama3.2-3b_2c6bccd_20261219_092547.json
make drift-runs REF=results/models_dev_ollama-llama3.2-3b.json CUR=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json   # refuses: the evidence file exists
```
