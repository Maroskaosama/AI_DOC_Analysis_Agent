# Phase 3: observability, traffic, judge and ablation

Branch `phase-3-observability`, built Dec 18 2026 while the Phase 2 real-model runs were still going. Nothing
here depends on the Phase 2 results; everything model-dependent is listed under **Pending** and runs with the
same commands once the winning model is chosen.

**Simulated vs real.** Everything run so far uses the **fake model** (deterministic rule-based stand-in) and is
marked `"kind": "simulated"` in `results/simulated/`. Those files prove the infrastructure works and regenerate
from one command with seed 42; they are **not** model-quality results. Grafana keeps them apart with the
`source` (user / simulator / shadow / eval) and `model` labels on every task metric.

## Done

| Rubric | Item | Where | Evidence |
| --- | --- | --- | --- |
| C10 | Spans per node, tool and LLM call with tokens, latency, model, prompt and app version; agent and MCP server spans in one trace | `common/telemetry.py`, `agent/graph.py`, `agent/llm.py`, `agent/mcp_client.py`, `mcp_server/tools.py` | `tests/test_telemetry.py` |
| C10 | Metrics: tasks, latency, confidence, tokens, LLM calls/latency/cost, tool runs/latency/retries/results, escalations, guard trips, injection flags, online checker, shadow, drift | `common/telemetry.py` | all 18 instruments reach Prometheus (local stack run) |
| C10 | Logs to Loki with trace ids | `OTelLogHandler` in `common/telemetry.py` | `test_logs_are_redacted_and_carry_the_trace_id` |
| C10 | PII redaction, two layers (on set and on export), spans and logs | `common/telemetry.py`, `common/redaction.py` | PII planted in a document and the request never reaches a span (`test_pii_in_documents_and_requests_never_reaches_spans`) |
| C10 | Dashboards as code: Overview, Tools, LLM cost and latency, Security and escalations, Experiments | `monitoring/build_dashboards.py` -> `monitoring/grafana/dashboards/` | test fails if the JSON is stale or queries a metric the code does not emit |
| C10 | 4 alerts as code, each tied to a simulator fault | `monitoring/grafana/provisioning/alerts.yaml` | all four fired in a local stack run (below) |
| Must-have | Traffic simulator: 300 sessions from dev-case templates, 5 fault kinds, per-user faults, online checker | `simulator/run.py`, `make simulate`, compose service `simulator` (profile `sim`) | `results/simulated/sim_normal_phase1_fake_seed42.json` |
| C10/C11 | Shadow rollout: 20% of sessions also run prompt v2 in the background, both scored against ground truth | `simulator/run.py`, `common.config.prompt_version_override` | `summary.shadow` in the simulator results |
| C10 | Drift: PSI on request features, KS on latency / confidence / tokens, phase 1 vs phase 2 mix | `simulator/drift.py`, `make sim-phase2` | `results/simulated/drift_fake.json`, Experiments dashboard |
| C9 | LLM judge (rubric prompt), blind label sheets for both students, Cohen's kappa judge vs each human and vs consensus | `evaluation/llm_judge.py`, `evaluation/judge/` | `tests/test_phase3.py` (pipeline with synthetic labels in a temp folder) |
| C8 | Multi-agent ablation: Supervisor / Extractor / Verifier with per-agent tool allowlists and persistent shared state in SQLite (`agent_state`) | `agent/multi_agent.py`, `evaluation/ablation.py`, ADR 0003 | `results/simulated/ablation_fake.json` |
| C10 | Prompt-injection monitoring (detection only; blocking is Phase 4) | `common/injection.py` | `test_injection_text_is_flagged` |
| C2 | ADRs | `docs/adr/0002-observability-stack.md`, `docs/adr/0003-single-vs-multi-agent.md` | |

### Local stack run (fake model, Dec 18)

`docker compose up -d otel-lgtm`, then the simulator on the host (in-process MCP, fake model):

| Step | Command | Result |
| --- | --- | --- |
| Phase 1 traffic | `make simulate` | 300 sessions, 61 with faults, 64 shadow runs, 97 s |
| Phase 2 traffic + drift | `make sim-phase2` | 300 sessions; PSI workflow 0.44, n_docs 0.54, chars 0.40 (drift), pages 0.09 (stable) |
| Tool faults | `make sim-tool-errors` | **Tool error rate high** fired |
| Poisoned requests | (phase 1/2 traffic, 15% faults) | **Prompt injection attempts** fired |
| Mismatched invoices | `make sim-escalations` | **Escalation spike** fired |
| LLM slowdown | `make sim-latency` | **p95 task latency high** fired (12 s per model call; comparisons also time out in extract_fields) |
| Ablation harness | `make ablation` | both arms 0.80 pass on 40 dev cases; multi-agent +1.3 model calls and +28% tokens per task (fake model) |
| Check | `make grafana-check` | every dashboard panel has data except LLM errors (the fake model never errors) and guard trips (no guard fired) |

## Alerts (runbook)

| Alert | Fires when | Simulator scenario | First look |
| --- | --- | --- | --- |
| Tool error rate high | tool errors > 10% of tool runs over 5 min, for 1 min | `make sim-tool-errors` | Tools dashboard: which tool and error code; Tempo table of failing tool spans |
| p95 task latency high | p95 task latency > 30 s over 5 min | `make sim-latency` | LLM dashboard: latency by purpose; `fault.llm_delay_s` on `llm.call` spans |
| Escalation spike | escalation rate (5 min) > 2x the hour before (baseline floored at 15%) | `make sim-escalations` | Security dashboard: escalations by reason; escalated traces |
| Prompt injection attempts | > 5 requests or documents with injection text in 5 min | `make sim-injection` | Security dashboard: pattern and source; traces with `security.injection_suspected` |

Alerts evaluate every 30 s; `noDataState: OK`, so a quiet system is not an incident.

## Pending: depends on the Phase 2 model choice

Run these with `MODEL` / `SIM_MODEL` set to the winning model (e.g. `ollama/qwen2.5:3b`):

- [ ] Simulator on the real model: `make simulate SIM_MODEL=<model>` then `make sim-phase2 SIM_MODEL=<model>` (or
      `docker compose --profile sim run --rm -e SIM_LLM_MODEL=<model> simulator`). On a CPU this takes hours at
      ~30 s per call; consider `SESSIONS=300` overnight. This is what ticks the must-have box with real traffic.
- [ ] Shadow experiment result on the real model (v1 vs v2 from the run above). Prompt v2 should first be rebuilt
      from the chosen model's dev failures (`make exemplars FROM=...`, Phase 2).
- [ ] Multi-agent ablation: `make ablation MODEL=<model> RUNS=3`, then fill in ADR 0003 and set it to accepted.
- [ ] LLM judge: `make judge-sample MODEL=<model>`, both students label blind, `make judge` + `make kappa`
      (target kappa >= 0.6; `evaluation/judge/README.md`).
- [ ] Re-run `make sim-tool-errors / sim-latency / sim-escalations / sim-injection` on the real stack and take
      screenshots of the four alerts firing for the report.

## Pending: not model-dependent, but outside this phase's list

- [ ] Failing traces exported to eval candidates (`scripts/export_failures.py`, plan Phase 4). The simulator
      already records each session's `trace_id` and Tempo finds failures with `{status = error}`.
- [ ] Blocking input/output guards and attack success rate before/after (Phase 4, C12); injection is only
      counted for now.
- [ ] 5 real user tests and the C1 timing baseline (team only).

Screenshots of this run (fake model, simulator traffic): `docs/screenshots/phase3/sim_fake_*.png`.
