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
| C10 | Drift: PSI on request features, KS on latency / confidence / tokens, phase 1 vs phase 2 mix | `simulator/drift.py`, `make sim-phase2` | `results/simulated/drift_fake_seed42.json` (same numbers as the original `drift_fake.json`, plus the command that regenerates it), Experiments dashboard |
| C9 | LLM judge (rubric prompt), blind label sheets for both students, Cohen's kappa judge vs each human and vs consensus | `evaluation/llm_judge.py`, `evaluation/judge/` | `tests/test_phase3.py` (pipeline with synthetic labels in a temp folder) |
| C8 | Multi-agent ablation: Supervisor / Extractor / Verifier with per-agent tool allowlists and persistent shared state in SQLite (`agent_state`) | `agent/multi_agent.py`, `evaluation/ablation.py`, ADR 0003 | `results/simulated/ablation_fake.json` |
| C10 | Prompt-injection monitoring (detection only; blocking is Phase 4) | `common/injection.py` | `test_injection_text_is_flagged` |
| C2 | ADRs | `docs/adr/0002-observability-stack.md`, `docs/adr/0003-single-vs-multi-agent.md` | |
| C9 | Human labelling tool for the blind judge sheets (one item at a time, saved after every answer); kappa refuses incomplete labels | `evaluation/llm_judge.py label`, `make judge-label` | `tests/test_phase3_resume.py` |
| C3 / C1 | User-study sheets and scorer: 5 app tasks + SUS, C1 manual baseline (time, recall, false alarms); rejects names and PII, never pads testers | `evaluation/user_study.py`, `evaluation/user_study/`, `docs/user_study.md` | `tests/test_phase3_resume.py` |
| All | Phase 2 evidence rules for every Phase 3 script: append-only results, checkpoint per session / case / item with `--resume`, real-model preflight, infrastructure failures counted under `outcomes` | `evaluation/checkpoint.py`, simulator, ablation, drift, judge | `tests/test_phase3_resume.py` (crash mid-run, resume, nothing redone) |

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

## Pending: depends on the Phase 2 model choice (runs on your laptop)

Exact Windows PowerShell commands, time estimates (Llama 3.2 3B: about 100 s per task) and resume steps for every
item: [`phase3_runbook_windows.md`](phase3_runbook_windows.md). Every run is checkpointed and resumable.

- [ ] Simulator on the real model (runbook 1b): 60 sessions about 2 h, 300 sessions about 10 h. The must-have
      (300 sessions with faults into live Grafana) is already met with the fake model; the real-model run adds real
      latency and the shadow result.
- [ ] Shadow experiment result on the real model (`summary.shadow` of that run; `--shadow-version v3` for a prompt
      built from the chosen model's dev failures).
- [x] Multi-agent ablation: done Dec 20 on Colab (M5, `--runs 3`), single agent kept, ADR 0003 accepted. Was: runbook 4: `--runs 1` about 3 h, `--runs 3` about 9 h; then fill in ADR 0003.
- [ ] LLM judge (runbook 5): sample about 1.5 h, two students label blind (30-45 min each), judge about 30 min, kappa.
- [ ] Final held-out run, 5 runs per case (runbook 7, Phase 5): about 3 h.

## Pending: needs your laptop, not the model choice

- [ ] Alert screenshots on your stack (runbook 3, fake model, about 15 min).
- [x] C1 timing baseline: 4 testers, `evaluation/user_study/c1_baseline.csv`, `python -m evaluation.c1_baseline`.
- [ ] 5 real user tests + SUS (C3; runbook 6; team only, 30-40 min per tester).

## Pending: not model-dependent, but outside this phase's list

- [x] Failing traces exported to eval candidates (`make export-failures`, Dec 19). Verified on the live stack:
      60 simulator sessions with 40% faults -> 16 failing traces in Tempo -> 16 candidates, each linked to its dev
      case via `sim.case_id`. Promotion to `dev/` stays a human step (`evaluation/dataset/candidates/README.md`).
- [ ] Blocking input/output guards and attack success rate before/after (Phase 4, C12); injection is only
      counted for now.

Screenshots of this run (fake model, simulator traffic): `docs/screenshots/phase3/sim_fake_*.png`.

## Audit (Dec 18 2026, before marking Phase 3 implemented)

### Verified (run, with output checked)
| Check | How | Result |
| --- | --- | --- |
| All automated tests | `pytest -q` (fake model) | 285 passed, 2 skipped (the 251 Phase 0-2 tests unchanged + 34 new) |
| No Phase 0-2 regression | dev eval on `main` and on this branch, compared case by case | identical on all 40 cases (pass 0.80, tool recall 0.95, precision 0.95, param 0.917, escalation 0.975) |
| CI eval gate, leakage | `make eval-gate`, `python -m evaluation.leakage` | gate passes; 0 held-out hits (scan now also covers `evaluation/judge/`) |
| Phase 0 compose smoke | GitHub Actions `compose` job on the PR head (builds the image, cited Q&A through app + mcp + otel-lgtm) | green |
| Spans per node / tool / LLM call, one trace across services | Tempo, real `otel-lgtm` | a remote-MCP session trace holds 20 simulator spans + 8 `aidoc-mcp` spans |
| PII never reaches Tempo or Loki | planted an email, phone and IBAN in a document and in the request, then searched the stored trace and Loki | none found; Loki line reads `[EMAIL] ... [PHONE]` |
| Dashboards provisioned, panels have data | `make grafana-check` | 5 dashboards; every panel has data except LLM errors and guard trips (fake model never errors, no guard fired) |
| Alerts provisioned and firing | simulator scenarios + `grafana_check --wait-firing` | all 4 fired (tool errors, escalation spike, p95 latency, injection) |
| Simulator, in-process MCP | `make simulate`, `make sim-phase2` | 300 + 300 sessions, faults, shadow, drift file |
| Simulator, remote MCP over HTTP | MCP server as a separate process, simulator `--mcp remote` | 30 sessions, per-user faults applied and cleaned up |
| LLM judge pipeline (fake) | sample 60 -> judge -> kappa with synthetic labels (tests) | works; label sheets carry no verdict |
| Ablation harness (fake) | `make ablation` | both arms run and scored identically; shared state persisted per hand-off |
| Secrets | gitleaks over the whole history and the working tree | no leaks (one verified false positive ignored by fingerprint) |

### Gaps closed on Dec 19 (second pass against the plan, the rubric and main after PRs 19 and 20)
- Phase 3 scripts now follow the evidence rules main adopted in PR 20: no results file, label sheet or verdicts
  file is ever replaced (timestamped run ids, `--overwrite` only on purpose, never for label sheets), and the
  simulator, ablation and judge checkpoint every finished unit, so an overnight real-model run that stops resumes
  instead of starting over. Real models get a preflight check; infrastructure failures are counted under
  `outcomes` and stay failures.
- Human evaluation support: terminal labelling tool, a complete-labels check before kappa, and the user-study /
  C1-baseline sheets with a validating scorer.
- `build_questions` returned almost every question when asked for fewer than 6 (negative slice); fixed.
- PII redaction masked dates (`2026-12-19`) as phone numbers, hiding due dates in traces; dates are kept now,
  phone numbers still redacted (test added).
- Drift refuses to compare runs from different models (it would measure the model change, not the traffic).
- Full suite after this pass: 345 passed, 2 skipped; dev eval identical to main (pass 0.80, 0 infrastructure
  failures); leakage 0 hits.

### Found and fixed on Dec 19
- Tool timeouts were reported as `internal_error`: the MCP client's task group wraps the deadline in an
  `ExceptionGroup`, so the timeout branch never ran (pre-existing since Phase 0, also on `main`). Timeouts now get
  the `timeout` code, so dashboards, alerts and failure reports show the right cause. Regression test added.

### Fixed during the audit
- Multi-agent shared state (`agent_state`, holds document text) had no expiry: it now expires with documents (7 days).
- Grafana in `otel-lgtm` gave anonymous visitors Admin by default: anonymous access is off; log in as admin/admin.
- The simulator shortened tool timeouts for every model: now only for the fake model, so real parsing and model
  calls are not cut off.
- CI now also runs the compose `simulator` service (20 sessions) after the smoke test.

### Not verified here (and why)
- Building the Docker image in this environment (no access to the Debian package mirror). The image build and
  compose smoke run in GitHub Actions instead; the new simulator compose step runs there on the next push.
- Anything on a real model (no Ollama here): see Pending.
- Grafana's default admin/admin password and ports 3000/4317/4318 published on all interfaces: acceptable for a
  laptop demo, not for a shared network (bind to 127.0.0.1 if needed).

## Rubric checklist (C3, C8, C9, C10)

| Criterion | Requirement | Status |
| --- | --- | --- |
| C3 | User controls autonomy | done (Phase 1: Manual / Assist / Agent) |
| C3 | Confidence shown | done (Phase 1 badges) |
| C3 | Graceful failure | done (Phase 1 failure cards; `make break-search`) |
| C3 | Tested with 5+ users | **pending, team only**: protocol in `docs/user_study.md`; sheets and scorer (`evaluation/user_study.py`) ready |
| C8 | Agent count justified, single vs multi-agent ablation | done: real-model ablation (M5), single 96.7% vs multi 55.0% pass, ADR 0003 accepted |
| C8 | Persistent shared state | done: SQLite `agent_state`, every hand-off saved, scoped by user, expires in 7 days |
| C9 | 50+ structured cases, 20% edge/adversarial, held-out split | done (Phase 2) |
| C9 | Tool recall, precision, parameter accuracy | done (Phase 2) |
| C9 | 5+ runs per case | **pending**: final held-out run, `--runs 5` (Phase 5) |
| C9 | Hallucination and fuzz tests | done (Phase 2) |
| C9 | LLM judge checked against human labels, kappa >= 0.6 | pipeline and labelling tool done; **pending**: real-model samples, two blind label sheets, kappa |
| C9 | Evals in CI block regressions | done (Phase 2 eval gate; still green) |
| C10 | OTel spans per node, tool, LLM call (tokens, latency, version) into Grafana + Tempo/Loki/Prometheus | done, verified live |
| C10 | Dashboards as code | done (5), verified live |
| C10 | 3+ alerts shown firing | done (4 fired, fake-model traffic); real-stack screenshots pending |
| C10 | Drift test (PSI or KS) | done (both), fake-model traffic; real-model rerun pending |
| C10 | Shadow or canary rollout | done (shadow v2 on 20%); **real-model result pending** |
| C10 | Failing traces exported to evals | done: `make export-failures` (Tempo + simulator results -> `evaluation/dataset/candidates/`, redacted, human review before promotion to dev), verified live |
| C10 | PII redacted | done, verified in Tempo and Loki |
| Must-have | Simulator 300+ sessions with faults into live Grafana | done with the fake model; real-model run pending (overnight on CPU) |
