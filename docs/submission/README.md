# Phase 5: submission package

| Document | What it is for |
|---|---|
| [`rubric_evidence.md`](rubric_evidence.md) | Every rubric line, must-have, cap and live check mapped to its evidence and status |
| [`runbook_windows.md`](runbook_windows.md) | Rubric line to experiment step (the one experiments runbook is `docs/experiments/runbook_windows.md`, PR #23), and the Phase 5 checks around the merge |
| [`demo_checklist.md`](demo_checklist.md) | The 15-minute demo with the five live checks, preparation and fallbacks |
| [`security_verification.md`](security_verification.md) | Final security pass: secret scans, control tests, sandbox checks, red-team evidence |
| [`../experiments/readiness_dec20.md`](../experiments/readiness_dec20.md) (PR #23) | Frozen commit, PR readiness, open rubric items, failed-PR and unseen-case rehearsals |
| [`../experiments/team_handoff_dec20.md`](../experiments/team_handoff_dec20.md) (PR #23) | Team handoff: status, frozen config, remaining commands (M7 r2c, M8, M9, M10) and the files each must produce |
| [`../user_study_kit/`](../user_study_kit/) (PR #23) | C3 five-user study: consent, task card, facilitator script, recording sheet, SUS |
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

## Status (updated December 19, afternoon)

**Done and verifiable now (on `main` plus this PR):** one-command compose with healthchecks, the committed
60-case eval set (33% edge/adversarial, held-out split), leakage check, fake-model CI gate, tool, guard,
hallucination, fuzz and isolation tests, approval gate and audit log, the submission tooling above, and the
security verification steps.

**Built in other PRs, waiting for Maro's merge:** observability, dashboards, alerts, simulator, PII redaction,
LLM judge, multi-agent ablation (PR #18); threat model, guards, red-team suite, RCAs, drift and shadow reports,
feedback collection (Phase 4 PR #22).

**Configuration frozen on dev (Dec 19, `docs/frozen_config.md`, PR #23):** Qwen 2.5 3B, BM25 + title, prompt v3.

**Needs a real-model run (code ready):** M7 and M10 on any GPU or the laptop CPU (`docs/experiments/runbook_portable.md`, PR #23):
M7 judge round 2c (no valid human label set yet: round 1 kappa 0.00, not met; round 2 attempt 1 rejected; C9 row of `rubric_evidence.md`), then the final held-out run (the C8 ablation, M5, is done); M9 Grafana check, alerts and screenshots (phase 1 + 2 simulation and drift done, C10 row)
on the laptop. M6 (red team, DeepTeam) is done: C12 row of `rubric_evidence.md`. `runbook_windows.md` here maps each rubric line to its step.

**Done since (Dec 19 afternoon, PR #23):** C1 human baseline measured (4 testers), Qwen 2.5 3B chosen for C2 (80% vs 70% on 40 dev cases; paired McNemar p = 0.424, so not significant; RCA 0007; ADR 0005 accepted); M3 dev check with title-aware retrieval 92.5%, ADR 0004 accepted, C6 recall@k with real embeddings.

**Needs people / a repository admin:** branch protection on `main` after the merges and the failed-PR demonstration (demo checklist check 6); C3 user study (5+ testers), blind judge labels by both students for round 2c (each sheet must fail at least 18 of the 20 known-wrong answers)
(and a note on how the round 1 sheets were produced), two timed demo rehearsals.
