# ADR 0003: Single agent in production, multi-agent as a measured ablation

Status: **proposed** (Phase 3, Dec 18 2026). The decision is confirmed or reversed by the real-model ablation
(`make ablation MODEL=<winning model> RUNS=3`), which waits for the Phase 2 model choice. Rubric C8 (L08).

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

## Pending
- Real-model run on the Phase 2 winner, then fill in this ADR's result table and set Status to accepted.
