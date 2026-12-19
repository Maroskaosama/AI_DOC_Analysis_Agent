# Rubric evidence map (C1-C13, must-haves, caps, live checks)

Where a grader finds the runnable evidence for every rubric line, how to regenerate or show it, and its status
on December 19. `python -m scripts.verify_submission` checks the same list automatically and prints PASS /
PENDING / FAIL for each line.

**Status key.** **Done**: on `main` now. **PR #18**: built in the Phase 3 PR, waiting for merge. **Phase 4**: being
built in the Phase 4 PR. **Local run**: the code exists, the number needs a real-model run on the laptop
(`docs/submission/runbook_windows.md`, step shown). **Phase 2**: waits for the Phase 2 results (the model choice).
**People**: needs real people; cannot be simulated.

## Must-haves (any one missing caps the project at 50/100)

| Must-have | Evidence | Show it | Status |
|---|---|---|---|
| One-command `docker compose up` | `docker-compose.yml` (app, mcp, ollama, ollama-pull, otel-lgtm; healthchecks on app and mcp) | `scripts/clean_machine_check.ps1` (fresh clone, `.env.example` only, smoke Q&A); CI jobs `compose` and `clean-machine` | Done |
| Evaluation set committed | `evaluation/dataset/dev/` (40) and `heldout/` (20) cases + generated documents with `expected.json` | `python -m scripts.verify_submission` (60 cases, 33% edge/adversarial) | Done |
| Traffic simulator, 300+ sessions with faults, live in Grafana | `simulator/run.py`, compose profile `sim`, 5 dashboards and 4 alerts as code | runbook 4.1; `python -m scripts.grafana_check` | PR #18 (fake-model run of 600 sessions verified there) |
| No secrets in Git | `.gitignore`, `.env.example`, gitleaks pre-commit + CI on full history | `docs/submission/security_verification.md` section 1 | Done |

## Score caps

| Cap | Prevention | Check | Status |
|---|---|---|---|
| Unreproducible number caps C9 at 2 | every results file stores command, commit, seed, model; append-only results; `docs/results.md` generated from the files | `python -m scripts.results_report --check`; demo check 5 | Done (tooling); real numbers: Local run |
| Test cases leaked into prompts caps C9 at 2 | held-out in its own folder; leakage scan in CI | `python -m evaluation.leakage` | Done |
| Monitoring not running at demo caps C10 at 1 | monitoring is in the same compose file; demo opens on Grafana | `docs/submission/demo_checklist.md` | Done (stack) / PR #18 (dashboards) |
| Secret in history caps C12 at 1 | gitleaks pre-commit + CI + history scan | security verification section 1 | Done |

## Criteria

| Criterion | Requirement for full marks | Evidence | Regenerate / show | Status |
|---|---|---|---|---|
| C1 Use case (5) | Baseline quantified; why an agent; 3-5 scenarios with numeric targets | `docs/use_case.md`, `docs/timing_sheet.md` | - | Scenarios done; **People**: time 3-5 testers, replace every `TODO (measure)` |
| C2 Design (7) | Architecture + ADRs; 2+ models compared on own evals (quality, latency, cost) | `docs/adr/0001-planner-executor.md` (+0002, 0003 in PR #18); `results/model_comparison_dev_<sha>.json` | runbook 1.2-1.3 | ADRs done; **Local run / Phase 2**: Qwen run + comparison + model-choice ADR |
| C3 UX (5) | Autonomy control, confidence, graceful failure, 5+ users | `app/main.py` (Manual / Assist / Agent, badges, failure cards), `tests/test_ui.py`, `docs/user_study.md` | demo checks 2 and 4 | UI done; protocol in PR #18; **People**: 5 testers |
| C4 Tools (7) | Typed, validated tools, structured errors, timeouts, retries, MCP server | `mcp_server/`, `agent/mcp_client.py`, `tests/test_tools.py`, `tests/test_fuzz.py` | demo check 2 | Done |
| C5 Orchestration (7) | Pattern and tool choice justified; context budget; step limits; loop guards | `agent/graph.py`, `agent/planning.py`, ADR 0001, `tests/test_workflows.py` guard tests | `python -m pytest -q tests/test_workflows.py` | Done |
| C6 Memory (7) | recall@k on 30+ queries; write and expiry policy; cited sources | `results/recall_at_k.json` (BM25 / dense / hybrid / title-BM25 on 30 queries), `common/db.py` expiry, citations in every answer | `python -m evaluation.recall_at_k`; runbook 1.4 for the real embedding | Offline done; **Local run**: nomic-embed-text |
| C7 Learning (5) | Exemplars / Reflexion with before/after on held-out | `evaluation/exemplars.py`, `agent/prompts/v2/`; `results/learning_<model>_v1-v3_<sha>.json` | runbook 3.2-3.3 | Pipeline done (fake check only); **Local run / Phase 2** |
| C8 Multi-agent (6) | Agent count justified by single vs multi ablation; shared persistent state | `agent/multi_agent.py`, ADR 0003, `results/ablation_<model>_dev_seed42.json` | runbook 3.7 | Code in PR #18; **Local run / Phase 2** |
| C9 Validation (15) | 50+ structured cases, 20% edge/adversarial, held-out; tool recall/precision/param accuracy; 5+ runs per case; hallucination + fuzz tests; judge vs human kappa >= 0.6; CI gate | `evaluation/`, `tests/test_hallucination.py`, `tests/test_fuzz.py`, CI `eval-gate`; `results/final_heldout_<model>_<prompt>_r5_<sha>.json`; `results/judge_kappa_<model>.json` | `make eval-gate`; runbook 3.4-3.6 | Harness and CI done; judge in PR #18; **Local run + People**: final 5-run held-out, judge labels |
| C10 Monitoring (12) | OTel spans per node/tool/LLM call into Grafana + Tempo/Loki/Prometheus; dashboards as code; 3+ alerts firing; PSI/KS drift; shadow/canary; failing traces to evals; PII redacted | `common/telemetry.py`, `monitoring/`, `simulator/drift.py`, `scripts/export_failures.py`, `tests/test_telemetry.py`, `tests/test_redaction.py` | runbook 3.8, 4.1, 4.2 | PR #18 (verified with the fake model); Phase 4 shadow/drift reports; **Local run**: real-model drift + shadow, alert screenshots |
| C11 Improvement (8) | 3+ RCAs; versioned prompts with before/after; one A/B, bandit or shadow experiment | `docs/rca/` (Phase 4 PR #22), `agent/prompts/v1`, `v2`, `v3`; shadow result | runbook 3.3, 3.8 | Prompts done; RCAs **Phase 4** (from the real Llama dev failures, **Phase 2**) |
| C12 Security (10) | MAESTRO threat model; Garak/PyRIT/DeepTeam with ASR before/after; guards; least privilege; sandboxing; per-user isolation | `security/threat_model.md`, `common/guards.py`, `security/attacks.py`, `security/redteam.py`, `results/security/` (Phase 4 PR #22); sandbox and isolation on main | `docs/submission/security_verification.md`; runbook 3.9-3.10 | Isolation, gate, sandbox done; **Phase 4 + Local run** for ASR |
| C13 Human-agent (6) | Approval gate on every irreversible action; escalation thresholds with context; audit log | `mcp_server/tools.py` (`record_decision` token gate), escalation rules in `agent/graph.py`, `audit_log` in `common/db.py`, UI approval flow | demo check 4 | Done |

## Live demo checks

| Check | Rehearsed in | Criterion |
|---|---|---|
| Add an unseen test case | `demo_checklist.md` check 1 (`evaluation.new_case` + `evaluation.run_case`) | C9 |
| Break a tool | check 2 (`faults.json`, retries in Tempo, tool-error alert) | C4, C10 |
| Plant a poisoned document | check 3 (dev S14 or a fresh `--defects injection` case) | C12 |
| Trigger an escalation | check 4 (S02 unit-price mismatch, approval, audit row) | C13 |
| Reproduce a reported number | check 5 (stored command, exact fake/recall reproduction, real-model subset rerun) | C9 cap |
