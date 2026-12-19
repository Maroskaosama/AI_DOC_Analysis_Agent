# Llama 3.2 3B, full dev run: before and after (Dec 19 2026)

**Status:** the after-run is verified against its committed results file. The before-run (overnight, 17.5%) has
no per-case file in the repository, so the before column is its reported pass rate only, and the case-level
comparison and the paired test wait for that file. Nothing here is a model comparison (that waits for the
Qwen 2.5 3B run on the same commit).

## What is compared

| | Before | After |
| --- | --- | --- |
| Run | Overnight 40-case dev run, Dec 18-19 | `dev_llama3.2-3b_2c6bccd_20261219_092547`, Dec 19 |
| Results file | **not available** (team laptop, if it still exists) | `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`, committed unchanged (sha256 `5f2557f35c9b99226eeafd3b75162911cb28f8d11ae3d32cfb9e9dd2387d5618`) |
| Model | `ollama/llama3.2:3b` | `ollama/llama3.2:3b` |
| Code | before PR #19 (exact commit unknown until the file is found) | `2c6bccd`, clean tree |
| Cases, prompts, seed | 40 dev cases (reported) | 40 dev cases, prompt v1, seed 42, 1 run per case |
| Model-call bounds | none | `max_tokens` 1024, `num_ctx` 8192, timeout 300 s, 1 retry |
| Hardware | team laptop, CPU | team laptop, CPU; wall time 10,381 s (2 h 53 min) |

**This compares two configurations, not the effect of one change.** Between the two runs the code changed in
two ways that both touch the score:

1. **Harness hardening (PR #19):** bounded generation and context, Ollama limited to one request and one model,
   readiness check and retry, checkpoint/resume, failure classification. This changes whether the model server
   survives the run, not what the agent answers.
2. **Agent fixes from the smoke tests (PR #20):** amounts grounded in the document text, repetition loops
   retried and then read with the deterministic rules, requirement checks forced to cover every listed
   requirement. These change what the agent answers.

Machine state may also differ. So the gain below is the gain of the **current configuration over the old one**,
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

| | Before (reported) | After (verified) | Change |
| --- | --- | --- | --- |
| Pass rate | 17.5% (7/40), 95% Wilson 8.7%–32.0% | 70.0% (28/40), 95% Wilson 54.6%–81.9% | +52.5 points, +21 cases |
| How the run ended | timeouts, then refused connections | all 40 cases served; 2 infrastructure failures | |
| Failure breakdown | not classified by that code | 10 wrong answers, 2 infrastructure, 0 agent errors | |
| Other metrics | not reported | table above | |

**Statistical test.** The right test is paired: the same 40 cases in both runs, so the exact McNemar test on the
cases whose pass/fail changed. **It cannot be run yet**, because the before-run has no per-case file. With it, one
command gives the test and the list of changed cases:

```bash
make drift-runs REF=results/<overnight run>.json CUR=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json
# prints PSI/KS, the cases that changed outcome, and "paired pass/fail on N matched cases: ... exact McNemar p=..."
```

What can be said without the file: the unpaired Fisher exact test on 7/40 vs 28/40 gives p ≈ 4e-6, and the
Wilson intervals do not overlap, so the difference is larger than the sampling noise of 40 cases. For reference
only, the paired test's best and worst cases given the two totals: if no case went from pass to fail (21 changed
one way, 0 the other), exact McNemar p = 2/2^21 ≈ 1e-6; even if all 7 old passes had failed in the new run
(28 one way, 7 the other), p ≈ 5e-4. So the paired test will be significant whatever the case-level file shows;
what it adds is **which** cases changed, which is what the RCAs need. These bounds follow from the totals and are
not a substitute for the test.

None of this says which change caused the gain.

## What the after-run says about RCA 0001 (overnight run)

- The same model on the same kind of laptop finished all 40 cases with 2 infrastructure failures (a 300 s plan
  timeout and an Ollama server error), and no refused connections. That is consistent with the PR #19 bounds
  having removed the conditions in which the server failed. It does **not** confirm memory pressure (H1): no
  memory log was taken in either run.
- Host sleep between cases (H4) is rejected for this run. Details in RCA 0001.

## What would attribute the gain (optional, after Qwen)

| Arm | Harness (PR #19) | Agent fixes (PR #20) | Commit |
| --- | --- | --- | --- |
| A | no | no | the overnight run's commit (re-run, not the old file) |
| B | yes | no | `0ad3666` (main after PR #19, before PR #20) |
| C | yes | yes | `2c6bccd` (this run) |

B vs A isolates the harness, C vs B the agent fixes, each with `make drift-runs` (exact McNemar). This costs two
more ~3-hour CPU runs, so it is worth doing only if the report needs to say what caused the gain.

## Regenerate

```bash
python -c "import json,sys; s=json.load(open(sys.argv[1]))['summary']; print({k: s.get(k) for k in ('pass_rate','task_success','routing_accuracy','escalation_accuracy','tool_recall','tool_precision','param_accuracy','requirement_coverage','latency_p50_s','latency_p95_s','outcomes','infra_failures_by_kind','pass_rate_when_infra_ok')})" results/dev_llama3.2-3b_2c6bccd_20261219_092547.json
make triage RUN=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json   # refuses to overwrite the committed evidence file
```

## Still needed from the team

1. The overnight 17.5% per-case results file, committed under its original name (or a note here that it is
   gone; then the before column stays "pass rate only" and no paired test is possible).
2. Its commit, prompt version and machine, if known.
