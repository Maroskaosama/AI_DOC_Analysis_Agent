# Phase 5: submission package

| Document | What it is for |
|---|---|
| [`rubric_evidence.md`](rubric_evidence.md) | Every rubric line, must-have, cap and live check mapped to its evidence and status |
| [`runbook_windows.md`](runbook_windows.md) | Every remaining local experiment in order, as PowerShell, with runtimes and resume steps |
| [`demo_checklist.md`](demo_checklist.md) | The 15-minute demo with the five live checks, preparation and fallbacks |
| [`security_verification.md`](security_verification.md) | Final security pass: secret scans, control tests, sandbox checks, red-team evidence |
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

## Status on December 19

**Done and verifiable now (on `main` plus this PR):** one-command compose with healthchecks, the committed
60-case eval set (33% edge/adversarial, held-out split), leakage check, fake-model CI gate, tool, guard,
hallucination, fuzz and isolation tests, approval gate and audit log, the submission tooling above, and the
security verification steps.

**Built in other PRs, waiting for Maro's merge:** observability, dashboards, alerts, simulator, PII redaction,
LLM judge, multi-agent ablation (PR #18); threat model, guards, red-team suite, RCAs, drift and shadow reports,
feedback collection (Phase 4 PR #22).

**Needs a local real-model run (code ready):** recall@k with a real embedding (runbook 1.4), C7 held-out
before/after (3.3), C9 final held-out 5 runs (3.4), judge sampling and grading (3.5), C8 ablation (3.7),
real-model drift and shadow (3.8), red team and DeepTeam (3.9-3.10), alert screenshots (4.1).

**Depends on the remaining Phase 2 results:** the C2 model comparison and the model choice (1.2-1.3); every
stage 3 step uses that model; the C7 exemplars come from its dev failures; the RCAs use its failing runs.

**Needs people:** C1 timing study (3-5 people), C3 user study (5+ testers), blind judge labels by both students
(kappa), two timed demo rehearsals.
