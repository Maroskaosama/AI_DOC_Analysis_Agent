# ADR 0003: Single agent in production, multi-agent as a measured ablation

Status: **accepted** (Dec 20 2026): the real-model ablation (M5) keeps the single agent under the rule fixed
before the run. Proposed Dec 18 (Phase 3). Rubric C8 (L08).

## Context
C8 gives top marks for justifying the agent count with a single vs multi-agent ablation and persistent shared
state. The plan (Scope) keeps one orchestrator in production and builds multi-agent only as an ablation, because
a 3B model on a CPU takes ~30 s per call and every extra agent adds calls.

## Options compared
| | Single planner-executor (`agent/graph.py`) | Supervisor / Extractor / Verifier (`agent/multi_agent.py`) |
| --- | --- | --- |
| Agents | 1 | 3, each with its own tool allowlist (least privilege) |
| Shared state | LangGraph state in memory | SQLite blackboard `agent_state`: every hand-off appends the full state; each agent loads it from SQLite |
| Extra model calls | none | Verifier `review` (disputes findings), Supervisor `supervise` (may add, never remove, an escalation) |
| Same guards | yes | yes: the agents reuse the graph nodes, so step limit, loop guard, budget and verification apply |

## Measured so far (fake model, infrastructure check only)
`results/simulated/ablation_fake.json`: both arms pass the same dev cases (the fake model never disputes), the
multi-agent arm makes 1.3 more agent-side model calls (3.3 vs 2.0) and 28% more tokens per task. This proves the harness,
not the decision: the fake model cannot show whether the Verifier's review catches real mistakes.

## Decision rule (fixed before the real run)
Keep the single agent unless the multi-agent arm improves task success or escalation accuracy by **5 points or
more** on the dev cases (mean of 3 runs) at no more than **2x** the p50 latency. Otherwise the added calls cost
more than they buy on a CPU-bound 3B model.

## Result: real-model ablation (M5, Dec 20)
Run: `results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json` (Qwen 2.5 3B, prompt v3, seed 42, 3 runs x 40
dev cases per arm = 240 executions, commit `059f78d`, clean tree, Colab T4). Analysis and charts:
`python -m scripts.ablation_analysis <that file>` -> `results/ablation_analysis_ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json`,
`docs/experiments/figures/c8_*.svg`. Every per-case value the file keeps recomputes exactly (pass rate, tool and
LLM calls, latency p50/p95, failure rate); task success, tool recall/precision and tokens are not kept per case
and are taken from the file's summary.

| Metric (mean of 3 runs) | Single | Multi | Multi - single |
| --- | ---: | ---: | ---: |
| Pass rate | 0.9667 | 0.55 | -0.417 |
| Task success | 0.9667 | 0.85 | -0.117 |
| Escalation accuracy | 0.9917 | 0.575 | -0.417 |
| Tool recall / precision | 0.9292 / 0.9721 | 0.9313 / 0.9725 | +0.002 / 0.000 |
| Tool calls per task | 3.642 | 3.65 | +0.008 |
| Agent-side LLM calls per task | 1.975 | 3.3 | +1.325 (1.67x) |
| Tokens per task | 2,865.5 | 3,579.6 | +714 (1.25x) |
| Latency p50 / p95 (s) | 6.162 / 20.592 | 6.707 / 21.053 | 1.09x / 1.02x |
| Failure rate | 0.025 | 0.025 | 0 |

**Against the rule:** task success -11.7 points and escalation accuracy -41.7 points (the rule needs +5 on either),
at 1.09x p50 latency. The multi-agent arm is not adopted; **the single agent stays in production.** Paired on the
same case and run: 65 both pass, 51 single only, 1 multi only, 3 both fail; at case level (majority of 3 runs)
17 cases single only, 0 multi only, exact McNemar p = 1.5e-5.

### Why the multi-agent arm loses: over-escalation
- **Confirmed from the file:** the arms make the same tool calls (recall and precision equal to 3 decimals) and
  every lost run is a run the multi-agent arm sent to a human when the case expects no escalation. 14 cases end
  "escalated" in all 3 multi runs and "answered" in all 3 single runs (compare DOC_003, 006, 007, 010, 011, 013, 014;
  requirements DOC_022, 023; Q&A DOC_025, 026, 027, 039, 040). Three more (Q&A DOC_028, 029, 030) keep the status the
  single arm passes with ("not_found", "not_found", "failed") but carry an escalation, because `graph.report` turns
  only "answered" into "escalated": the 9 runs are the exact gap between the file's escalation accuracy (0.575) and
  the status-based one (0.65). Escalations on no-escalation cases: compare 0.78 of runs (single 0.04), Q&A 0.62
  (0.00), requirements 0.33 (0.00), extraction 0 (0).
- **Task success falls only through the status.** The 15 extra task failures are the 5 escalated Q&A cases x 3
  runs: the Q&A scorer requires the status "answered", so an escalated correct answer fails the task. 15 + DOC_012's
  3 runs = 18 failures = 0.85.
- **Which agent escalated, by elimination on the code path** (the file does not log escalation reasons or the
  Supervisor's decision): the Verifier's `review` call runs only when there are findings; the Supervisor's
  `supervise` call always runs. In 11 lost cases (DOC_013, 022, 023, 025-030, 039, 040) the multi run made exactly
  one more LLM call than the single run, so `review` did not run and only the Supervisor could add the escalation
  (it adds `low_confidence` when it answers "escalate" and no check raised a reason). In the 6 other lost compare
  cases (two extra calls) either the Verifier disputed a finding (confidence capped at 0.5, so it escalates) or the
  Supervisor escalated; the file cannot separate them.
- **Hypothesis, not tested:** the Supervisor prompt (`agent/prompts/multi_agent_v1/supervise.md`, written against
  the fake model, no exemplars) invites an escalation "when the summary shows a problem the checks missed", and a 3B
  model reads that as a reason to escalate almost any non-trivial result. Tuning that prompt would need new dev runs
  and is out of scope at the freeze.
- One case moved the other way: DOC_009 passes 3/3 in the multi arm and 2/3 in the single arm (one single run
  escalated); this is the run-to-run variation already seen in M3/M4.

### Consequences
- Production keeps the single planner-executor (`agent/graph.py`); `agent/multi_agent.py` stays as the ablation arm
  with its shared SQLite state (C8 evidence), and nothing in the frozen configuration changes.
- Adding agents on a 3B model adds model calls (+67%) and tokens (+25%) and, here, judgment calls that the
  deterministic checks already make better. A second opinion is only useful if it is calibrated; ours is not.
- Limits: dev cases only (no held-out run of the multi arm), one model, the multi-agent prompts as built.
