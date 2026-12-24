# Final technical sign-off

State on Dec 24 2026. Marks, evidence and limitations for C1-C13: [`rubric_audit.md`](rubric_audit.md). What is still open:
[`final_checklist.md`](final_checklist.md). The agent is frozen at the tag `final-freeze` (`c504cc2`); everything after it is
documentation, evidence, evaluation tooling and results.

## Phases

| Phase | Exit gate | Status |
|---|---|---|
| 0 Foundation | `docker compose up` answers with a citation; Grafana opens; CI green | done Dec 17 |
| 1 Core agent | Four workflows run; a broken tool shows retry, then a failure card; 30 cases scored | done |
| 2 Evaluation | Model and recall@k tables regenerate; CI blocks a bad PR | done; blocked merge shown Dec 24 (PR #25) |
| 3 Observability | 300 sessions in Grafana; 3+ alerts firing | done Dec 21, fake model |
| 4 Hardening | Attack success before/after; every number from one command | done |
| 5 Freeze and demo | Final held-out run; clean-machine start; secret scan; two demo rehearsals | technical part done; **timed rehearsals open** |

## Milestones

| | What | Result |
|---|---|---|
| M1-M2 | Model comparison, paired test | Qwen 80%, Llama 70% on 40 dev cases; p = 0.42, not significant |
| M3 | Dev check on the final code | 92.5% |
| M4 | Prompt v3 vs v1 on dev, freeze | 39/40 vs 37/40; v3 frozen |
| M5 | Single vs multi-agent | 96.7% vs 55.0%; single agent kept |
| M6 | Red team | Own suite 0/30 with guards off and on; DeepTeam reported 35-45%, no real breach in the 30 failing verdicts reviewed |
| M7 | Judge vs human labels | **kappa 0.4753 / 0.4490, target 0.6 not met.** Retrospective evaluation 0.8936, labels collected after the judge ran |
| M8 | User study | Six participants, 30 of 30 tasks completed: 12 alone, 18 with help. 80% under the facilitator criteria. SUS not collected |
| M9 | Simulated traffic | Two runs of 300 sessions, drift detected, four alerts seen firing |
| M10 | Held-out, 20 cases x 5 runs per prompt | 90% with v1 and with v3: no gain |

How 12, 18 and 80% fit together: a task done alone counts 1. The six helped attempts at task 2 count 1, because the audit log shows
the outcome. The twelve helped attempts at tasks 3 and 5 count one half. That gives 24 of 30.

## Deliverables

| Deliverable | Path |
|---|---|
| Installation and overview | `README.md` |
| Technical report | `docs/experiments/report_draft.md` |
| All numbers, generated | `docs/results.md`, from `results/` |
| Use case and human baseline | `docs/use_case.md`, `docs/pdf/use_case.pdf` |
| Plan, phases, work split | `AI Doc capstone plan.md`, `docs/work_split.md` |
| Design decisions, failure analyses | `docs/adr/`, `docs/rca/` |
| Agent, tools, app | `agent/`, `mcp_server/`, `document_processing/`, `common/`, `app/`, `docker-compose.yml` |
| Evaluation set and code | `evaluation/dataset/`, `evaluation/` |
| Monitoring and simulator | `monitoring/`, `simulator/`, `docs/experiments/m9_simulation.md`, `docs/screenshots/` |
| Security | `security/`, `results/security/`, `docs/submission/security_verification.md` |
| Human evaluation | `docs/experiments/m7_judge_kappa.md`, `docs/experiments/m7_followup_protocol.md` |
| User study | `docs/user_study_report.md`, `evaluation/user_study/` |
| CI regression block | `docs/submission/ci_regression_evidence.md` |
| Deployment and troubleshooting | `docs/submission/deployment_evidence.md` |
| Rubric assessment | `docs/submission/rubric_audit.md`, `docs/submission/c9_checklist.md`, `docs/submission/rubric_evidence.md` |

## Reproduce the checks

```bash
pytest -q                                                    # 495 tests; two need Tesseract, otherwise they are skipped
make eval-gate
python -m evaluation.leakage
python -m scripts.results_report --check
python -m scripts.verify_submission --final
```
