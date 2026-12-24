# Phase 5: submission package

| Document | What it is for |
|---|---|
| [`rubric_audit.md`](rubric_audit.md) | Audit of C1-C13, must-haves and caps: status, estimated marks, limitations, remaining work |
| [`c9_checklist.md`](c9_checklist.md) | C9 requirement by requirement: status, evidence, numbers, limitations, estimated marks |
| [`rubric_evidence.md`](rubric_evidence.md) | Every rubric line, must-have, cap and live check mapped to its evidence and status |
| [`runbook_windows.md`](runbook_windows.md) | Rubric line to experiment step (the one experiments runbook is `docs/experiments/runbook_windows.md`, PR #23), and the Phase 5 checks around the merge |
| [`demo_checklist.md`](demo_checklist.md) | The 15-minute demo with the five live checks, preparation and fallbacks |
| [`deployment_evidence.md`](deployment_evidence.md) | Where the stack has run: teammate's laptop, Colab, CI, and the laptop where it did not succeed |
| [`final_signoff.md`](final_signoff.md) | Phases 0-5, milestones M1-M10, deliverables and how to repeat the checks |
| [`final_checklist.md`](final_checklist.md) | What is left before submitting and on the demo laptop |
| [`security_verification.md`](security_verification.md) | Final security pass: secret scans, control tests, sandbox checks, red-team evidence |
| [`../experiments/readiness_dec20.md`](../experiments/readiness_dec20.md) (PR #23) | Frozen commit, PR readiness, open rubric items, failed-PR and unseen-case rehearsals |
| [`ci_regression_evidence.md`](ci_regression_evidence.md) | C9 "evals in CI block regressions": demo PR #25, its red eval-gate, and the merge block on `main` |
| [`../experiments/final_plan_dec22_24.md`](../experiments/final_plan_dec22_24.md) (PR #23) | Dec 22-24 plan: remaining runs (M8, M10) and submission steps |
| [`../experiments/team_handoff_dec20.md`](../experiments/team_handoff_dec20.md) (PR #23) | Team handoff: status, frozen config, remaining commands (M7 r2c, M8, M9, M10) and the files each must produce |
| [`../user_study_kit/`](../user_study_kit/) (PR #23) | C3 five-user study: consent, task card, facilitator script, recording sheet, SUS |
| [`../user_study_report.md`](../user_study_report.md) | C3 user study report: rubric compliance, task results, audit evidence and limits |
| [`../results.md`](../results.md) | All numbers, generated from `results/` (real-model and fake/simulated kept apart) |

## Tools

| Command | Make target | Does |
|---|---|---|
| `python -m scripts.verify_submission` | `make verify` | Must-haves, caps and C1-C13 evidence; exit 1 only on a FAIL. `--final` also fails on PENDING |
| `python -m scripts.results_report` | `make report` | Regenerates `docs/results.md`; `--check` fails if it is stale |
| `python -m scripts.final_eval --model M` | `make final-eval FINAL_MODEL=M` | C9 final held-out run, 5 runs per case, refuses the fake model, dirty code and leakage; same command resumes |
| `python -m scripts.record_environment --label L` | `make record-env` | Ollama version, model digests, image digests, package versions behind the real runs |
| `scripts\clean_machine_check.ps1 [-Fake]` | `make clean-check[-fake]` | Fresh clone, `.env.example` only, `docker compose up`, smoke Q&A, dashboards, simulator |

CI runs `verify_submission` (job `submission`) and the fake-model clean-machine check (job `clean-machine`) on
every pull request.

## Status (updated December 24)

**Done and verifiable now (on `main`):** one-command compose with healthchecks, the committed
60-case eval set (33% edge/adversarial, held-out split), leakage check, fake-model CI gate, tool, guard,
hallucination, fuzz and isolation tests, approval gate and audit log, the submission tooling above, and the
security verification steps.

**Also merged:** observability, dashboards, alerts, simulator, PII redaction,
LLM judge, multi-agent ablation (PR #18); threat model, guards, red-team suite, RCAs, drift and shadow reports,
feedback collection (Phase 4 PR #22).

**Configuration frozen on dev (Dec 19, `docs/frozen_config.md`, PR #23):** Qwen 2.5 3B, BM25 + title, prompt v3.

**Real-model runs:** all done. M10 done Dec 22 (Colab T4, `c504cc2`, seed 42, 20 held-out x 5 runs per arm): v1 and v3 both 90% task success, 95% escalation accuracy, 0% hallucination (0/15 scored QA runs), 0% infrastructure failures; v3 did not improve held-out task success.
Also done: M5 ablation, M6 red team (with DeepTeam), M7 judge (kappa target not met, reported as is), M9 monitoring (all four alerts seen firing); see the C8-C12 rows of
`rubric_evidence.md`. `runbook_windows.md` here maps each rubric line to its step.

**Done since (Dec 19 afternoon, PR #23):** C1 human baseline measured (4 testers), Qwen 2.5 3B chosen for C2 (80% vs 70% on 40 dev cases; paired McNemar p = 0.424, so not significant; RCA 0007; ADR 0005 accepted); M3 dev check with title-aware retrieval 92.5%, ADR 0004 accepted, C6 recall@k with real embeddings.

**Done Dec 24:** branch protection on `main` and the failed-PR demonstration (PR #25); the full Docker stack with the real model on the teammate's laptop.

**Needs people:** the open items in [`final_checklist.md`](final_checklist.md), and two timed demo rehearsals.
