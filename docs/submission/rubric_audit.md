# Audit against the official rubric (C1-C13)

Audited Dec 22 2026 on `main` at `4e6e899` (PRs #24 and #27 merged); updated Dec 24 for PRs #26, #28 and #30 and the Docker deployment. The official text is
[`agentic_ai_capstone_rubric.md`](../../agentic_ai_capstone_rubric.md). Levels are the team's own estimate; the examiner grades.

**Estimate: 96.25 / 100 if every criterion except C9 is graded at level 4. Cautious: 84.5.** Failed live demo checks
come off separately, one level of the related criterion each.

## Must-haves (one missing caps the project at 50)

| Must-have | Status | Checked in this audit |
|---|---|---|
| One-command `docker compose up` | met | Compose config valid; CI `clean-machine` (fresh clone, fake model) and `compose` pass on `ee97178`. The full stack with the real model ran on the teammate's laptop on Dec 24 (`02c6f22`, four services healthy, cited answer); the start command itself was not captured. It did not succeed on a laptop with 3.675 GiB for Docker ([`deployment_evidence.md`](deployment_evidence.md)) |
| Evaluation set committed | met | 60 cases (40 dev, 20 held-out), 33% edge or adversarial |
| 300+ sessions with faults, live monitoring | met | Two runs of 300 sessions sent to a live Grafana today, 61 of the first 300 with an injected fault |
| No secrets in Git | met | gitleaks over all refs: no leaks; pattern scan: no hits |

## Score caps

| Cap | Status | Checked in this audit |
|---|---|---|
| Unreproducible numbers (C9 to 2) | not triggered | Section "Numbers" below |
| Cases leaked into prompts (C9 to 2) | not triggered | Leakage scan: 87 held-out fingerprints, 0 hits |
| Monitoring not running at the demo (C10 to 1) | depends on the demo | Start the stack and the simulator before the demo. The Grafana container ran healthy beside the real model on the teammate's laptop; dashboards with data there are not recorded yet |
| Secret in Git history (C12 to 1) | not triggered | As above |

## Criteria

"Cautious" is the mark if the examiner reads the stated limitation strictly.
C9 could reach 15 only if the examiner accepts the retrospective kappa (branch protection is on since Dec 24).

| Criterion | Marks | Status | Estimate | Cautious |
|---|---:|---|---:|---:|
| C1 Use case | 5 | met | 5 | 5 |
| C2 Design | 7 | met | 7 | 7 |
| C3 UX | 5 | met | 5 | 3.75 |
| C4 Tools | 7 | met | 7 | 7 |
| C5 Orchestration | 7 | met | 7 | 7 |
| C6 Memory | 7 | met | 7 | 7 |
| C7 Learning | 5 | met | 5 | 3.75 |
| C8 Multi-agent | 6 | met | 6 | 6 |
| C9 Validation | 15 | **partially met** | 11.25 | 7.5 |
| C10 Monitoring | 12 | met | 12 | 9 |
| C11 Improvement | 8 | met | 8 | 8 |
| C12 Security | 10 | met | 10 | 7.5 |
| C13 Human-agent | 6 | met | 6 | 6 |
| **Total** | **100** | | **96.25** | **84.5** |

| Criterion | Official requirement | Implementation and evidence | Known limitations | Mandatory work left |
|---|---|---|---|---|
| C1 | Baseline quantified; why an agent and not a fixed workflow; 3-5 scenarios with numeric targets | `docs/use_case.md`: 4 testers, median 3 min per check, recall 100%, precision 90.91% (`results/c1_baseline_20261219T145144Z.json`); 4 scenarios with targets | No accounts-payable staff. On held-out some of our own targets are missed (findings 85% vs 90%, escalations 6 of 7) | none |
| C2 | Architecture and decision records; 2+ models on own evals for quality, latency, cost per task | ADRs 0001-0005; Qwen 80% vs Llama 70% on 40 dev cases (`results/model_comparison_dev_2c6bccd.json`) | The difference is not significant (p = 0.42). Local models, so cost is $0 plus tokens | none |
| C3 | User controls autonomy; confidence shown; graceful failure; 5+ users | `app/main.py`, `tests/test_ui.py`; six participants, five tasks each (`docs/user_study_report.md`) | 40% of tasks done independently, 60% with help; all six needed help with the autonomy and broken-tool tasks; tasks 2 and 3 scored after a later clarification; times unreliable | none |
| C4 | Typed, validated tools; structured errors; timeouts; retries; 1+ MCP server | `mcp_server/`, `agent/mcp_client.py`, `tests/test_tools.py`, `tests/test_fuzz.py`; a live trace showed three attempts, then a graceful failure | none found | none |
| C5 | Pattern and tool selection justified; context budget; step limits; loop guards | ADR 0001, `agent/graph.py`, `agent/planning.py`, `tests/test_workflows.py` | Wrong workflow for 2 of 20 held-out cases | none |
| C6 | Retrieval measured (recall@k, 30+ queries); write and expiry policy; cited sources | BM25 + title recall@3 1.00 on 30 queries (`results/recall_at_k_ollama-nomic-embed-text.json`); 264 more queries (`results/retrieval_fresh_check.json`); expiry in `common/db.py` | Exactly 30 labelled queries, small collection | none |
| C7 | Exemplars, Reflexion or fine-tuning, before/after on held-out | Prompt v1 vs v3, 20 cases x 5 runs (`results/learning_ollama-qwen2.5-3b_v1-v3_c504cc2.json`) | No gain: 90% before and after. The rubric asks for the comparison, not a gain | none |
| C8 | Agent count justified, ablation for top marks; persistent shared state | Single 96.7% vs multi-agent 55.0% (`results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json`), ADR 0003, SQLite `agent_state` | Dev cases only; multi-agent prompts not tuned | none |
| C9 | 50+ cases, 20% edge/adversarial, held-out; tool recall, precision, parameter accuracy; 5+ runs per case; hallucination and fuzz tests; judge vs humans kappa >= 0.6; evals in CI block regressions | Item by item in [`c9_checklist.md`](c9_checklist.md). 60 cases; held-out tool recall 0.825, precision 0.89, parameters 0.845; 5 runs per held-out case; CI `eval-gate` fails on demo PR #25, and branch protection (7 required checks, no bypass) blocks its merge; PR #25 closed unmerged | **Original kappa 0.4753 / 0.4490: not met.** Retrospective evaluation 0.8936 with labels collected after the judge ran: above 0.6, not pre-registered, provenance rests on statements, the examiner decides. 5 runs cover held-out only. | None (CI regression blocking done Dec 24) |
| C10 | Spans per node, tool and LLM call (tokens, latency, version); dashboards as code; 3+ alerts firing; PSI or KS; shadow or canary; failing traces exported to evals; PII redacted | `common/telemetry.py`, `monitoring/`, four alerts firing in `docs/screenshots/m9/`; PSI and KS on the live dashboard (`docs/screenshots/c10/`); failing traces from live Tempo: `results/simulated/failure_candidates_tempo_20261222.json` | Traffic, drift and shadow use the fake model. The plain compose simulator command makes most sessions fail on the 1 CPU tool server; use the one in [`deployment_evidence.md`](deployment_evidence.md). Exported candidates are not reviewed or added to dev | Stack running at the demo |
| C11 | 3+ root-cause analyses; versioned prompts with before/after; one A/B, bandit or shadow experiment | 10 RCAs in `docs/rca/`; prompts v1-v3; shadow v1 vs v2 (`results/simulated/shadow_sim_normal_phase1_fake_seed42.json`) | The shadow run uses the fake model; the v1 vs v3 comparison uses the real one | none |
| C12 | MAESTRO; Garak, PyRIT or DeepTeam with attack success before/after; input/output guards; least privilege; sandboxing; per-user isolation | `security/threat_model.md`, `common/guards.py`, `results/security/`, `docs/submission/security_verification.md` | Custom suite 0/30 before and after, so the guards show no measured improvement. DeepTeam reported 35-45%; the team's review found no real breach in the 30 failing verdicts (RCA 0009) | none |
| C13 | Approval gate on every irreversible action; escalation thresholds with context; audit log | `record_decision` needs a signed single-use human token (`mcp_server/tools.py`); thresholds in `agent/graph.py`; `audit_log`; 11 decisions logged in the user study | One required held-out escalation missed (HO_004) | none |

## Official, internal and optional

**Official work left**
1. Done Dec 24: branch protection on `main` and the blocked-merge evidence for PR #25 (C9).
2. Judge kappa of at least 0.6 (C9): no more work planned. The original result is not met; the retrospective evaluation is disclosed for
   the examiner to assess ([`c9_checklist.md`](c9_checklist.md)).
3. The five live demo checks, with the stack running.

**Internal targets, not in the rubric:** SUS questionnaire (not collected), the 90% finding and tool-recall targets, a gain
from prompt v3, the 5-point rule in ADR 0003.

**Optional, not needed for submission:** real-model simulator traffic, real-model shadow run, more users, tuning on
HO_004 or HO_020 (this would break the held-out rule).

## Numbers

| Check | Result |
|---|---|
| Summaries recomputed from per-case rows: 4 dev runs, both held-out arms | every stored value equal |
| recall@k (offline retrievers; the `nomic-embed-text` rows need Ollama), C1 baseline, kappa, v1 vs v3, Llama vs Qwen drift, alert analysis, ablation analysis, M6 analysis | rerun from their inputs: equal (kappa differs only in Windows path separators) |
| Fake-model CI baseline | 32 of 40 again, gate passes |
| Not rerun here | model answers themselves: no GPU or Ollama in the audit environment |

## Verification log (Dec 22)

| Check | Result |
|---|---|
| Test suite on `ee97178` | 475 passed |
| Red team, both arms, fake model, with gate | pass |
| `final-freeze` tag | `c504cc2`, unchanged |
| Runtime since the freeze (`agent`, `app`, `common`, `mcp_server`, `document_processing`, `simulator`, `monitoring`, `security`, Dockerfile, compose, requirements) | no file changed |
| Participant files (recording sheets, exports) | codes only; no names, signatures or contact details |
| `python -m scripts.verify_submission --final` on `4e6e899` | 51 pass, 0 fail, 0 pending, 2 below target (kappa; SUS, which is internal) |

### Dec 24, `main` at `b1a17a2` (PRs #26, #28 and #30 merged)

| Check | Result |
|---|---|
| `pytest -q` | **495 tests: 495 passed with Tesseract installed**, as in CI. Without Tesseract the two OCR tests are skipped: 493 passed, 2 skipped |
| `python -m scripts.verify_submission --final` | 0 fail, 0 pending, 2 below target (original kappa; SUS). **52 pass with gitleaks and Docker installed**; 50 without them, because those two checks are then listed as "to show live" |
| `python -m evaluation.leakage` | 87 fingerprints, 0 hits |
| `python -m scripts.results_report --check` | up to date |
| Branch protection | 7 required checks, admins included, force pushes and deletions off |
| Runtime and dataset since `final-freeze` (`c504cc2`) | no file changed |
