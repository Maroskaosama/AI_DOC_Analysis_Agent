# Llama 3.2 3B, full dev run: before and after (draft, Dec 19 2026)

**Status: draft built from the numbers reported by the team, not from committed results files.** Neither the
new results file nor the overnight 17.5% file is in the repository yet. Every number below that is marked
"reported" must be checked against its file once committed; every number marked "derived" is arithmetic on the
reported numbers, and is regenerated from the file by the commands at the end. Nothing here is a model
comparison (that waits for the Qwen 2.5 3B run on the same commit).

## What is compared

| | Before | After |
| --- | --- | --- |
| Run | Overnight 40-case dev run, Dec 18-19 | Full 40-case dev run, Dec 19 |
| Results file | not committed (team laptop, if it still exists) | `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (on the team laptop, not committed yet) |
| Model | `ollama/llama3.2:3b` | `ollama/llama3.2:3b` |
| Code | before PR #19 (exact commit to be read from the file's `git.commit`) | `2c6bccd` (main after PR #19 and PR #20) |
| Cases, split, prompts | 40 dev cases, prompt v1 (to confirm from the file) | 40 dev cases, prompt v1 (to confirm from the file) |
| Hardware | team laptop, CPU only | team laptop, CPU only (to confirm: same machine, same Docker memory limit) |

**This compares two configurations, not the effect of one change.** Between the two runs the code changed in
two ways that both touch the score:

1. **Harness hardening (PR #19):** bounded generation and context, Ollama limited to one request and one model,
   readiness check and retry, checkpoint/resume, failure classification. This changes whether the model server
   survives the run, not what the agent answers.
2. **Agent fixes from the smoke tests (PR #20):** amounts grounded in the document text, repetition loops
   retried and then read with the deterministic rules, requirement checks forced to cover every listed
   requirement. These change what the agent answers.

Other things may also differ (machine load, Docker memory, Ollama version, whether the laptop slept). So the
gain below is the gain of the **current configuration over the old one**. It is not evidence that the
hardening alone caused it, and the write-up must not say so. Separating the two needs an ablation (see
"What would attribute the gain").

A second caveat: the PR #20 fixes were found on four dev cases (DOC_001, DOC_016, DOC_020, DOC_025), which are
part of these 40. Those four were tuned against, so the fair comparison of the fixes' generalisation is the pass
rate on the other 36 dev cases, and in the end the held-out run.

## Headline numbers

| Metric | Before (reported) | After (reported) | Change |
| --- | --- | --- | --- |
| Pass rate / task success | 17.5% (7/40) | 70.0% (28/40) | +52.5 points, +21 cases (derived) |
| Routing accuracy | not available | 90% | |
| Escalation accuracy | not available | 95% | |
| Tool recall | not available | 80.63% | |
| Tool precision | not available | 83.25% | |
| Parameter accuracy | not available | 71.91% | |
| Requirement coverage | metric did not exist | 100% | |
| Median latency per case | not available | 139.6 s | |
| P95 latency per case | not available | 646.4 s | |
| Wrong answers | unknown (not classified) | 10 | |
| Infrastructure failures | unknown (not classified; run ended in timeouts and refused connections) | 2 | |
| Agent errors | unknown | 0 | |

"Not available" means the team reported only the pass rate for the overnight run. If that results file
still exists, the empty cells fill in from it (the overnight code already wrote routing, escalation and tool
scores; it did not write outcomes or requirement coverage).

The two infrastructure failures stay in every headline number as failed cases (CLAUDE.md rule): the reported
score is **70%**, not 28/38.

### Derived from the reported numbers

| Quantity | Value | How |
| --- | --- | --- |
| Failed cases after | 12 = 10 wrong answers + 2 infrastructure failures + 0 agent errors | outcome counts |
| Pass rate when the server could serve the case (diagnostic only, never reported as the score) | 73.7% (28/38) | `pass_rate_when_infra_ok` |
| Infrastructure failure rate after | 5% (2/40) | |
| 95% Wilson interval, before | 8.7% to 32.0% | 7/40 |
| 95% Wilson interval, after | 54.6% to 81.9% | 28/40 |
| Fisher exact test, 7/40 vs 28/40 (unpaired) | p ≈ 4e-6 | two-sided |
| Escalation errors after | about 2 of 40 | 95% of 40 |
| Routing errors after | about 4 of 40 (may include the 2 infrastructure failures if they stopped before routing) | 90% of 40 |

The intervals do not overlap and the unpaired test is far below 0.05, so the difference is larger than the
sampling noise of 40 cases. It still says nothing about *which* change caused it (above). The proper test on
the same 40 cases is paired (McNemar on the cases that changed outcome), which needs both per-case files:
`make drift-runs` lists those cases.

Latency: the median of 139.6 s per case is above the 4-case smoke test's 100.9 s, and the p95 of 646 s is long.
Whether the slow tail is the two infrastructure failures (each waits for retries and recovery) or slow
successful cases can only be read from the per-case `latency_s` and `outcome` in the file.

## What the after-run says about RCA 0001 (overnight run)

- The same model on the same kind of laptop finished all 40 cases with 2 infrastructure failures, against an
  overnight run that ended in timeouts and refused connections. That is consistent with the PR #19 bounds
  (generation cap, fixed context, one request at a time) having removed the conditions under which the server
  failed. It does **not** confirm the memory-pressure hypothesis (H1): no memory log was taken in either run.
- The two remaining infrastructure failures are the next evidence for H1-H4: their `infra_error.kind` and
  `source` are in the new file (`infra_failures_by_kind`). RCA 0001 is updated to say what is now known and what
  is still open.

## What would attribute the gain (optional, after Qwen)

Run the same 40 cases on one machine with:

| Arm | Harness (PR #19) | Agent fixes (PR #20) | Commit |
| --- | --- | --- | --- |
| A | no | no | the overnight run's commit (re-run, not the old file) |
| B | yes | no | `0ad3666` (main after PR #19, before PR #20) |
| C | yes | yes | `2c6bccd` (this run) |

B vs A isolates the harness, C vs B the agent fixes, each with a paired McNemar test. This costs two more
~2-hour CPU runs; it is worth doing only if the report needs to claim what caused the gain. Otherwise the
report states the before/after as a configuration comparison, as this document does.

## Regenerate every number here (once the files are committed)

```bash
# headline and outcome split of the new run
python -c "import json,sys; s=json.load(open(sys.argv[1]))['summary']; print({k: s.get(k) for k in ('pass_rate','task_success','routing_accuracy','escalation_accuracy','tool_recall','tool_precision','param_accuracy','requirement_coverage','latency_p50_s','latency_p95_s','outcomes','infra_failures_by_kind','model_errors_by_kind','pass_rate_when_infra_ok')})" results/dev_llama3.2-3b_2c6bccd_20261219_092547.json

# failed-case triage table for RCA 0006 (reads the file only, writes a new evidence file)
make triage RUN=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json

# paired view: PSI/KS and the cases that changed outcome (needs the overnight file)
make drift-runs REF=results/<overnight run>.json CUR=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json
```

## Still needed from the team

1. Commit `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (or upload it to the project).
2. Commit the overnight 17.5% results file if it still exists on the laptop, under its original name. If it is
   gone, say so here, and the before column stays "pass rate only".
3. Confirm the overnight run's commit, prompt version and machine.
