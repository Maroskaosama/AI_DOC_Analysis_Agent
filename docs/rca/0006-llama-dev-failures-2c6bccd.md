# RCA 0006: the 12 failed cases of the Llama 3.2 3B full dev run at `2c6bccd` (framework, evidence pending)

| | |
| --- | --- |
| Seen in | Full 40-case dev run, `ollama/llama3.2:3b`, commit `2c6bccd`, Dec 19 2026, team laptop (CPU). Results file `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (not committed yet) |
| Severity | Failed cases: 10 wrong answers, 2 infrastructure failures, 0 agent errors (reported) |
| Status | **Open. Framework only: no per-case root cause is stated until the results file and traces are read.** |

This is not one failure but twelve, so it is written as a triage framework: how each failed case gets a
symptom from the results file, then a root cause from the trace, the documents and a reproducing test. Cases
that share a root cause become one numbered RCA (0007, ...) from `TEMPLATE.md`; this file keeps the index.

## Symptom (reported by the team)
Pass rate 70% (28/40). Routing 90%, escalation 95%, tool recall 80.63%, tool precision 83.25%, parameter accuracy
71.91%, requirement coverage 100%, latency p50 139.6 s, p95 646.4 s. Failed: 10 wrong answers, 2 infrastructure
failures, 0 agent errors.

## Evidence
- What we have: the summary numbers above, as reported.
- What we do not have yet: the per-case results file, the traces (Tempo, if the stack was up during the run),
  the Ollama log. **Without them, which cases failed and why is unknown.** The rows below stay placeholders.
- What the reported numbers already rule out: no agent errors, so no failure is an exception in our code;
  requirement coverage 100%, so no failure is the "requirement not checked" mode of RCA 0004.
- What they hint at, to check and not to conclude: routing 90% means about 4 cases picked the wrong
  workflow (fewer if the 2 infrastructure failures count as routing misses); escalation 95% means about 2 wrong
  escalation decisions; parameter accuracy (71.91%) is the weakest tool metric.

## Method

### Step 1: triage from the results file (mechanical, no judgement)

```bash
make triage RUN=results/dev_llama3.2-3b_2c6bccd_20261219_092547.json
# -> docs/rca/evidence/dev_llama3.2-3b_2c6bccd_20261219_092547_triage.md (refuses to overwrite)
```

`scripts/triage_failures.py` reads only the results file. For each failed case it lists what the scorer
recorded and names the **first failing stage** in pipeline order:

| Stage | Read from the results row | Typical question for step 2 |
| --- | --- | --- |
| Infrastructure | `outcome = infra_failure`, `infra_error.kind` / `source` | Which call, after how long, what did Ollama log at that time? (RCA 0001 H1-H4) |
| Agent error | `outcome = agent_error`, `errors` | Which exception, which node? (none in this run) |
| Routing | `routing_ok = false`, `workflow` | Did `classify` misread the request, or is the request ambiguous? |
| Tool selection | `tool_recall < 1` or a `must_not_call` tool | Did the model's plan miss a tool, and did plan validation or the template fallback (`plan_source`, `plan_error`) catch it? |
| Tool arguments | `param_accuracy < 1` | Which argument: file, field, requirement text? Is the value in the request? |
| Task output | `task_success = false` with the scorer's `details` (missing/extra findings, wrong fields, requirement status, Q&A status, citation) | Did a tool return the wrong thing, or did the model misread a right tool result? |
| Escalation | task right, `escalation_correct = false` | Which escalation reason fired, or which one should have? |

The first failing stage is a symptom. Two cases with the same stage can have different root causes, and one
root cause can show at different stages.

### Step 2: root cause per case (needs evidence)
For each case, in this order, and stop at the first point that explains the failure:

1. The trace of that case (`make export-failures`, or Tempo by `case_id` if the stack was up): the `llm.call`
   spans (truncated? prompt trimmed? repetition?), the tool spans (ok, error code, latency).
2. The case's documents and expected result (`evaluation/dataset/dev/`): is the expected answer really in the
   document and reachable by the tools? **Do not change the case, the ground truth or the scorer** (frozen until
   the Qwen run finishes); if the case looks wrong, write it down as an open question for the team.
3. Classify the cause with the failure taxonomy below.
4. Reproduce it: a regression test named after the root cause (fake or "liar" model), as in RCAs 0002-0004.
5. Only then propose a fix, and do not apply it until the Qwen 2.5 3B run on `2c6bccd` has finished, so both
   models are measured on the same code.

### Failure taxonomy (where the root cause lives)

| Code | Class | Example on this project | Fix lives in |
| --- | --- | --- | --- |
| I | Infrastructure | Ollama timeout, refused connection (RCA 0001) | compose, `agent/llm.py` bounds, hardware |
| M1 | Model: routing | request sent to the wrong workflow | classifier prompt (new version) or rule |
| M2 | Model: planning | plan misses a required tool, or calls an extra one | `agent/planning.py` validation / template |
| M3 | Model: arguments | wrong file, field or requirement passed to a tool | planning validation, tool input checks |
| M4 | Model: reading | right tool result, wrong conclusion or extraction (RCA 0002 kind) | grounding in code, prompt version |
| M5 | Model: generation | repetition loop, truncated or unparseable output (RCA 0003 kind) | `agent/llm.py` recovery, fallback |
| T | Tool | the deterministic tool is wrong (parser, search miss, arithmetic) | `mcp_server/tools.py`, `document_processing/` |
| E | Escalation policy | right findings, wrong escalate / do-not-escalate | `agent/graph.py` policy |
| C | Case or scorer question | the expected result looks wrong or too strict | **not changed now**; noted for the team |

## Per-case table (placeholders until the results file is read)

| # | Case | Scenario | Outcome | First failing stage (step 1) | Class (step 2) | Root cause | Evidence | Regression test | RCA |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | _tbd_ | _tbd_ | infra_failure | infrastructure | I? | _not established_ | | | 0001 |
| 2 | _tbd_ | _tbd_ | infra_failure | infrastructure | I? | _not established_ | | | 0001 |
| 3 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 4 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 5 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 6 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 7 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 8 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 9 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 10 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 11 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |
| 12 | _tbd_ | _tbd_ | wrong_answer | _tbd_ | _tbd_ | _not established_ | | | |

## Cross-model check (after the Qwen 2.5 3B run on `2c6bccd`)
For each case: failed on both models, on Llama only, or on Qwen only. A case that fails on both models with
the same symptom points at the tool, the policy or the case (classes T, E, C); one that fails on one model only
points at that model (M1-M5). Do not use this to pick the cases to fix on held-out: held-out failures stay unread
until the final run.

## Root cause
Not established for any of the 12 cases.

## Fix
None yet, by decision: no change to code, prompts, dataset, scoring, ground truth or eval configuration until
the Qwen 2.5 3B run on the same commit finishes.

## Verification
- Done: `tests/test_triage_failures.py` (the triage reads only the results file, orders stages, lists only
  failed cases, never overwrites).
- Pending: everything per case.

## Open
1. Results file committed or uploaded.
2. Step 1 table generated and pasted into the per-case table.
3. Step 2 per case, grouped into RCAs 0007+.
