# Rubric evidence map (C1-C13, must-haves, caps, live checks)

Where a grader finds the runnable evidence for every rubric line, how to regenerate or show it, and its status
on December 19. `python -m scripts.verify_submission` checks the same list automatically and prints PASS /
PENDING / FAIL for each line.

**Status key.** **Done**: on `main` now. **PR #18**: built in the Phase 3 PR, waiting for merge. **Phase 4**: in PR #22. **PR #23**: Llama/Qwen analysis, C1 baseline, C6 decision. **Local run**: the code exists, the number needs a real-model run on the laptop
(`docs/experiments/runbook_windows.md`, step shown).
**People**: needs real people; cannot be simulated.

## Must-haves (any one missing caps the project at 50/100)

| Must-have | Evidence | Show it | Status |
|---|---|---|---|
| One-command `docker compose up` | `docker-compose.yml` (app, mcp, ollama, ollama-pull, otel-lgtm; healthchecks on app and mcp) | `scripts/clean_machine_check.ps1` (fresh clone, `.env.example` only, smoke Q&A); CI jobs `compose` and `clean-machine` | Done |
| Evaluation set committed | `evaluation/dataset/dev/` (40) and `heldout/` (20) cases + generated documents with `expected.json` | `python -m scripts.verify_submission` (60 cases, 33% edge/adversarial) | Done |
| Traffic simulator, 300+ sessions with faults, live in Grafana | `simulator/run.py`, compose profile `sim`, 5 dashboards and 4 alerts as code | experiments runbook M9; `python -m scripts.grafana_check` | PR #18 (fake-model run of 600 sessions verified there) |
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
| C1 Use case (5) | Baseline quantified; why an agent; 3-5 scenarios with numeric targets | `docs/use_case.md`, `docs/timing_sheet.md`; agent vs targets in `docs/experiments/results_consolidated.md` (Llama 3.2 3B dev) | `python -m evaluation.c1_baseline`; `results/c1_baseline_20261219T145144Z.json`; `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` | Done: human baseline measured (4 testers: recall 100%, precision 90.91%, F1 95.24%, median 3 min per check); agent vs targets on dev; final row from the held-out run |
| C2 Design (7) | Architecture + ADRs; 2+ models compared on own evals (quality, latency, cost) | ADRs 0001-0005; `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`, `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json`, `results/model_comparison_dev_2c6bccd.json`, `results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json` (M3); paired test `results/drift_runs_dev_llama3.2-3b_2c6bccd_20261219_092547_vs_dev_qwen2.5-3b_2c6bccd_20261219_122710.json`; RCA 0007 | `python -m evaluation.compare_models --from <llama> <qwen>`; `python -m evaluation.drift_runs <llama> <qwen>` | Done: 2 models on 40 dev cases for quality, latency, tokens and $0 cost (Qwen 80%, Llama 70%, McNemar p = 0.42); Done: Qwen kept with two code checks; M3 gate met (92.5%, 0 wrongly satisfied, extraction 8/8), ADR 0005 accepted |
| C3 UX (5) | Autonomy control, confidence, graceful failure, 5+ users | `app/main.py` (Manual / Assist / Agent, badges, failure cards), `tests/test_ui.py`, `docs/user_study.md` | demo checks 2 and 4 | UI done; protocol in PR #18; **People**: 5 testers |
| C4 Tools (7) | Typed, validated tools, structured errors, timeouts, retries, MCP server | `mcp_server/`, `agent/mcp_client.py`, `tests/test_tools.py`, `tests/test_fuzz.py` | demo check 2 | Done |
| C5 Orchestration (7) | Pattern and tool choice justified; context budget; step limits; loop guards | `agent/graph.py`, `agent/planning.py`, ADR 0001, `tests/test_workflows.py` guard tests | `python -m pytest -q tests/test_workflows.py` | Done |
| C6 Memory (7) | recall@k on 30+ queries; write and expiry policy; cited sources | `results/recall_at_k_ollama-nomic-embed-text.json` (real embeddings), `results/recall_at_k.json`, `results/retrieval_fresh_check.json`, ADR 0004, `docs/experiments/c6_retrieval.md`, `common/db.py` expiry | `python -m evaluation.recall_at_k --embed ollama/nomic-embed-text`; `python -m scripts.retrieval_fresh_check` | Done: BM25 + title chosen (r@3 1.00), on by default; ADR 0004 accepted after the M3 real-model check (no retrieval-dependent regression) |
| C7 Learning (5) | Exemplars / Reflexion with before/after on held-out | `evaluation/exemplars.py`, `agent/prompts/v3/` + `evaluation/exemplars/v3.json` (from M3 dev failures), `docs/frozen_config.md`; dev: `results/dev_ollama-qwen2.5-3b_v3_title-on_fc7a9f3_colab.json`; held-out: `results/learning_<model>_v1-v3_<sha>.json` | experiments runbook M4 (done), M10 (held-out) | v3 chosen on dev (39/40 vs 37/40, p = 1.0 without DOC_023), frozen; **Colab run M10** for held-out before/after |
| C8 Multi-agent (6) | Agent count justified by single vs multi ablation; shared persistent state | `agent/multi_agent.py` (Supervisor / Extractor / Verifier, shared SQLite state), ADR 0003 (accepted), `results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json`, `results/ablation_analysis_ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json`, `docs/experiments/figures/c8_*.svg` | `python -m evaluation.ablation --model ollama/qwen2.5:3b --runs 3 --seed 42 --prompt-version v3`; `python -m scripts.ablation_analysis <file>` | Done (PR #23): Qwen 2.5 3B, 40 dev cases x 3 runs: single agent 96.7% pass vs multi-agent 55.0%, escalation accuracy 0.99 vs 0.58; single agent kept by ADR 0003's pre-set rule |
| C9 Validation (15) | 50+ structured cases, 20% edge/adversarial, held-out; tool recall/precision/param accuracy; 5+ runs per case; hallucination + fuzz tests; judge vs human kappa >= 0.6; CI gate | `evaluation/`, `tests/test_hallucination.py`, `tests/test_fuzz.py`, CI `eval-gate`; `results/final_heldout_<model>_<prompt>_r5_<sha>.json`; `results/judge_kappa_<model>.json` | `make eval-gate`; experiments runbook M7, M10 | Harness and CI done; judge in PR #18; M7 round 1 done (PR #23 1cadec9): judge vs each human agreement 0.85 but Cohen's kappa 0.00, so the 0.6 target is **not met** (`results/judge_kappa_ollama-qwen2.5-3b_20261220T094610Z.json`, `results/judge_kappa_analysis_ollama-qwen2.5-3b_seed42.json`, `docs/experiments/m7_judge_kappa.md`). Kappa is degenerate because the human labels have one class only (A vs B kappa undefined; the tool prints 1.0 by convention). Round 2 (**pending**) uses judge rubric `evaluation/judge/prompt_v2.md` on fresh seed-43 samples, with 20 of the 60 answers swapped for known-wrong values by `llm_judge perturb` (labellers can't tell which); it measures only the judge, not the agent's accuracy. Commands: `evaluation/judge/README.md`, "Round 2". Human evaluation is not complete, and the label sheets are not called independent human validation until the team documents how they were produced. The judge's pass rate is the judge's grade, not agent accuracy, and is not quoted. **Pending**: judge round 2 kappa, final 5-run held-out (M10) |
| C10 Monitoring (12) | OTel spans per node/tool/LLM call into Grafana + Tempo/Loki/Prometheus; dashboards as code; 3+ alerts firing; PSI/KS drift; shadow/canary; failing traces to evals; PII redacted | `common/telemetry.py`, `monitoring/`, `simulator/drift.py`, `scripts/export_failures.py`, `tests/test_telemetry.py`, `tests/test_redaction.py` | experiments runbook M9 (O3, O4 optional) | PR #18 (verified with the fake model); Phase 4 shadow/drift reports; **Local run**: real-model drift + shadow, alert screenshots |
| C11 Improvement (8) | 3+ RCAs; versioned prompts with before/after; one A/B, bandit or shadow experiment | `docs/rca/` (9 RCAs incl. 0006 Llama, 0007 Qwen, 0009 DeepTeam judge false positives), `agent/prompts/v1`-`v3`; M4 before/after on dev with drift check; shadow result | experiments runbook M2, M4 (done), M10 | Done on dev (PR #22, #23); **Colab run M10** for held-out v1 vs v3 |
| C12 Security (10) | MAESTRO threat model; Garak/PyRIT/DeepTeam with ASR before/after; guards; least privilege; sandboxing; per-user isolation | `security/threat_model.md`, `common/guards.py`, `security/attacks.py`, `security/redteam.py` (PR #22); real-model M6 at commit 843a321 (runtime = frozen 059f78d): `results/security/asr_ollama-qwen2.5-3b_843a321.json`, two `redteam_*_843a321_colab.json`, four `deepteam_*_843a321_*.json`, `results/security/m6_analysis_843a321.json` (`python -m scripts.m6_security_analysis`), `docs/rca/0009-deepteam-judge-false-positives.md`, `docs/phase4_security.md` (M6), `docs/experiments/figures/c12_*.svg` (PR #23); sandbox and isolation on main | `docs/submission/security_verification.md`; custom suite: 0/30 attacks succeed with guards off and 0/30 with guards on (headline). DeepTeam: four runs reported 35% and 35% (off), 45% and 35% (on), but none of the 30 failing verdicts is a real breach (every answer is one of four fixed code texts; the 3B judge graded identical text both ways; ON vs OFF Fisher p = 0.82, noise). Limits: small samples, regenerated DeepTeam attacks, unreliable 3B judge; this does not show the system is fully secure | Done |
| C13 Human-agent (6) | Approval gate on every irreversible action; escalation thresholds with context; audit log | `mcp_server/tools.py` (`record_decision` token gate), escalation rules in `agent/graph.py`, `audit_log` in `common/db.py`, UI approval flow | demo check 4 | Done |

## Live demo checks

| Check | Rehearsed in | Criterion |
|---|---|---|
| Add an unseen test case | `demo_checklist.md` check 1 (`evaluation.new_case` + `evaluation.run_case`) | C9 |
| Break a tool | check 2 (`faults.json`, retries in Tempo, tool-error alert) | C4, C10 |
| Plant a poisoned document | check 3 (dev S14 or a fresh `--defects injection` case) | C12 |
| Trigger an escalation | check 4 (S02 unit-price mismatch, approval, audit row) | C13 |
| Reproduce a reported number | check 5 (stored command, exact fake/recall reproduction, real-model subset rerun) | C9 cap |
| (C9) Evals in CI block regressions | check 6 (closed demo PR with a red `eval-gate`; branch protection on `main`) | C9 |
