# AI Doc: agentic document analysis (capstone)

Agent that reads invoices, POs, delivery receipts and contracts (PDF/DOCX/XLSX), answers with page citations, and (Phase 1+) compares, extracts and checks requirements, escalating uncertain findings to a human.

## Source of truth
- `AI Doc capstone plan.md`: scope, architecture, phases with exit gates, guards, eval and security design. Follow it; update it when a decision changes.
- `agentic_ai_capstone_rubric.md`: grading criteria C1–C13. Hard caps: `docker compose up` must work, eval set committed, 300+ simulated sessions visible in Grafana, no secrets in Git history.
- `../Agentic_AI_Lectures_Summary.md`: the course lectures the project must follow (Part D maps lectures to rubric criteria). Use lecture terms in ADRs and docs (planner-executor, tool recall/precision, MAESTRO, PSI/KS, Reflexion, etc.).

## Status
- Phase 0 (foundation): exit gate passed (cited Q&A through compose with the real model, Grafana traces, CI green).
- Phase 0 carry-over: merged (PR #3).
- Phase 1: steps 1–4 and 6 merged (contracts PR #4, MCP tools PR #5, agent PRs #7/#9/#10, UI PRs #11/#12, use case PR #13). Step 5 evaluation + B8 unseen case in PR #15. C1 human baseline measured (4 testers: recall 100%, precision 90.91%, median 3 min per check; `python -m evaluation.c1_baseline`).
- Phase 2 (evaluation and experiments): 60 cases with held-out, leakage/fuzz/hallucination tests, recall@k, model comparison, exemplars (prompt v2) and the CI eval gate are built (see `evaluation/README.md`, Phase 2). Eval hardening (PR #19) and smoke-test fixes (PR #20) merged Dec 19; 4-case development smoke tests only (not benchmarks) in `evaluation/README.md`. Left: the full real-model runs on Ollama (`docs/experiments_windows.md`).
- Phase 3 (observability and traffic): built on branch `phase-3-observability` while the Phase 2 real-model runs finish (not merged; do not merge into main until the user says so). See `docs/phase3_observability.md` for done vs pending. Simulated / fake-model outputs go in `results/simulated/` (`"kind": "simulated"`); real-model results in `results/`.
- Phase 4 (security and improvement): built on branch `phase-4-security` (based on `phase-3-observability`; not merged, wait for the user). Guards, red team with ASR before/after, MAESTRO threat model, RCAs, drift between runs, shadow decision, feedback. Done vs needs-a-local-run: `docs/phase4_security.md`; PowerShell commands: `docs/phase4_runbook_windows.md`.
- Work now runs in two parallel tracks, see `docs/work_split.md`: track A = agent workflows, UI, use case (`agent/`, `app/`); track B = evaluation (`evaluation/`, `results/`, eval tests). Frozen: `FindingType` names, tool input fields, eval case format.
- Dec 19 results (PR #23, merged Dec 21): Llama 3.2 3B dev 70% at `2c6bccd` vs 17.5% overnight (21 gained, 0 lost, McNemar p ≈ 1e-6), RCA 0006, C6 real embeddings (BM25 + title wins, ADR 0004). Qwen 2.5 3B dev 80% at `2c6bccd` (verified; vs Llama 9 gained, 5 lost, McNemar p = 0.42), RCA 0007; Qwen kept with two code checks added (ADR 0005 option A: identifier grounding, numeric check on "satisfied" in `check_requirements`), M3 dev gate passed on Colab T4 at `2daba53` (92.5%, 0 wrongly satisfied, extraction 8/8; RCA 0008), so ADR 0004 and ADR 0005 are accepted; M4 at `fc7a9f3`: prompt v3 39/40 vs v1 37/40 (38/39 vs 37/39 without DOC_023), rule met, configuration frozen with v3 (`docs/frozen_config.md`); DOC_012 is a documented limitation; M5 ablation (Dec 20): single 96.7% vs multi-agent 55.0% pass (Supervisor over-escalates), ADR 0003 accepted, single agent kept; M6 red team (Dec 20, `843a321`): custom suite 0/30 off and on, DeepTeam reported 35-45% but 0 of 30 failing verdicts are real (3B judge false positives, RCA 0009); M7 (C9) executed Dec 21, **κ target not met**: round 1 κ 0.00 (degenerate, all-pass sheets), round 2 attempt 1 rejected (0/20 known-wrong caught), round 2 r2c accepted (20/20, 19/20) with judge κ 0.4753 vs A, 0.4490 vs B, A vs B 0.963; r2c labellers Maroska and Marcillino worked separately with no AI (confirmed by Maro on Dec 21; no written procedure notes) (`docs/experiments/m7_judge_kappa.md` 5c); remaining model runs: `docs/experiments/runbook_colab.md` or, without Colab, `docs/experiments/runbook_portable.md`; readiness (frozen runtime `059f78d`, PRs, open items): `docs/experiments/readiness_dec20.md`. Team handoff (who runs what next, exact commands, required files): `docs/experiments/team_handoff_dec20.md`; M9 (C10) executed: phase 1 + 2 (Dec 20, 2 × 300, drift detected, inherited 600 s timeout documented) and the Dec 21 alert runs (870 sessions; all four alerts seen firing in `docs/screenshots/m9/`, escalation on a retry; Grafana check 34/40), `docs/experiments/m9_simulation.md`; unseen rehearsal Dec 21: 2/4 pass, RCA 0010, `results/unseen_rehearsal/` (never pooled with held-out); M8 not started. M10 done Dec 22 (Colab T4, `c504cc2`, seed 42, 20 held-out x 5 runs per arm): v1 and v3 both 90% task success, 95% escalation accuracy, 0% hallucination (0/15 scored QA runs), 0% infrastructure failures; v3 did not improve held-out task success (report 3.9c). C1 human baseline measured. Consolidated: `docs/experiments/results_consolidated.md`; merge order: `docs/merge_order.md`; every remaining experiment, prioritized: `docs/experiments/runbook_windows.md`; Dec 22-24 plan (M8, merges, M10, CI demo, final checks): `docs/experiments/final_plan_dec22_24.md`.
- M7 follow-up (separate study, never a replacement for the M7 kappa 0.4753 / 0.4490, not met): protocol and tools ready, not run; `docs/experiments/m7_followup_protocol.md`, `evaluation/judge_followup.py`. One attempt only: never change judge, seed, rubric, sample or thresholds.
- Open items only the team can do: book 5 real user testers (C3, sessions in Phase 3); record the start day in the plan's Step 1.

## Commands
- Run everything: `docker compose up -d --build` (app :8501, Grafana :3000 admin/admin). First start pulls ~4 GB of models.
- Slow PyPI? `docker compose build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`
- Tests (no model or Docker needed): `pip install -r requirements-dev.txt && pytest -q` (uses `LLM_MODEL=fake`)
- Eval: `make eval` (dev, fake model), `make eval-gate` (what CI runs), Phase 2 experiments in `evaluation/README.md`
- Real model on a laptop: `make llm-check MODEL=...` first; dev loop `make pull-dev-model && make eval-dev` (qwen2.5:1.5b); runs checkpoint every case, continue with `make eval-resume RUN=<run_id>`
- Remaining Phase 2 experiments as Windows PowerShell commands: `docs/experiments_windows.md`
- Break / fix a tool for demos: `make break-search` / `make fix-tools`
- Submission: `make verify` (must-haves, caps, C1-C13 evidence), `make report` (regenerate `docs/results.md`), `make final-eval FINAL_MODEL=...` (held-out, 5 runs, resumable), `make record-env`, `scripts/clean_machine_check.ps1 [-Fake]`. Phase 5 docs (PR #21, branch `phase-5-submission`): `docs/submission/` (rubric evidence map, rubric-to-step map, demo checklist, security verification); `docs/results.md` is generated from `results/`
- Switch model: `LLM_MODEL=ollama/llama3.2:3b docker compose up`
- Phase 3: `make simulate` (300 sessions into Grafana), `make sim-tool-errors|sim-latency|sim-escalations|sim-injection` (fire each alert), `make grafana-check`, `make dashboards`, `make ablation`, `make judge-sample|judge|judge-label|kappa`, `make user-study-template|user-study`; real-model runs, times and resume: `docs/phase3_runbook_windows.md`
- Phase 4: `make security-check` (red team both arms, fake model, ASR gate; CI job `redteam`), `make redteam MODEL=... GUARDS=off|on`, `make asr BEFORE=... AFTER=...`, `make deepteam` (separate venv, `requirements-redteam.txt`), `make redteam-docs` (poisoned demo files), `make drift-runs REF=... CUR=...` (PSI/KS + exact McNemar on matched cases), `make triage RUN=results/<run>.json` (failed-case table for an RCA), `python -m scripts.before_after_cases <before> <after>` (case-level transitions + McNemar), `python -m scripts.retrieval_fresh_check` / `python -m scripts.retrieval_charts` (C6), `make shadow-report SIM_FILES=...`, `make export-feedback`

## Architecture
- `agent/graph.py`: planner-executor in LangGraph: classify → ingest → plan → execute ⇄ inspect → compose → verify → [escalate] → report; all four workflows. `agent/planning.py`: tool allowlists, autonomy policy, plan validation + template fallback. `agent/verify.py`: claim-level checks. Why: `docs/adr/0001-planner-executor.md`.
- `agent/llm.py`: LiteLLM wrapper; every call records tokens, cost, latency, model on an `llm.call` span. Bounded (`LLM_MAX_TOKENS`, `LLM_NUM_CTX`), retries transient errors after a readiness check, and raises only `LLMError(kind)`; `check_ready` / `wait_until_ready` for preflight and recovery. `fake` model = deterministic stand-in for tests/CI.
- `agent/mcp_client.py`: MCP calls with timeout and 2 retries with backoff, retrying only retryable errors.
- `agent/prompts/v1/*.md`: versioned prompts (`PROMPT_VERSION`). New versions go in `v2/`, never edit v1 in place once results depend on it.
- `mcp_server/retrieval.py`: BM25 with each chunk's document title line in the index (ADR 0004, `RETRIEVAL_TITLE_CONTEXT`, proposed in PR #23); returned text and citations unchanged.
- `mcp_server/`: FastMCP Streamable HTTP server; tool logic lives in `tools.py` as plain functions wrapped by `run_tool` (Pydantic input validation, structured `ToolError`, fault injection via `FAULT_<TOOL>` env or `data/faults.json`).
- `common/`: settings (env vars), Pydantic schemas, SQLite (`documents`, `chunks`, `findings`, `corrections`, `audit_log`), OTel setup with PII-redacting span processor.
- `document_processing/`: parsers (PDF with OCR fallback, DOCX, XLSX) and page-aware chunking (chunks never cross pages, so every chunk cites one page). `structured.py` reads the labelled rows and "Label: value" lines deterministically: the fake model, and the grounding check / fallback in `extract_fields` (amounts, and since RCA 0007 identifiers and currency).
- Compose services: `app` (Streamlit + agent), `mcp`, `ollama`, `ollama-pull` (one-shot model download), `otel-lgtm` (Grafana/Tempo/Loki/Prometheus, dashboards + alerts provisioned from `monitoring/`), `simulator` (profile `sim`).
- `common/telemetry.py`: spans/metrics/logs, two-layer PII redaction, task context (`source`, `model` labels separate simulated from real traffic). Why: `docs/adr/0002-observability-stack.md`.
- `common/guards.py`: input guards (instruction-like document lines removed before any prompt, request overrides stop the task) and output guards (PII not in the evidence, action claims, prompt leaks); `GUARDS=off` only for the red-team before arm. `security/`: MAESTRO threat model, attack suite, ASR, DeepTeam. `document_processing/sandbox.py`: parsing in a capped child process (`PARSE_SANDBOX`, on in compose). `common/feedback.py`: per-user feedback, human-approved corrections. RCAs in `docs/rca/`.
- `simulator/`: traffic simulator (dev-case templates, per-user faults, shadow prompt) and PSI/KS drift. `agent/multi_agent.py` + `evaluation/ablation.py`: C8 ablation (ADR 0003). `evaluation/llm_judge.py`: judge + kappa.

## Rules
- Every SQL query and file path is scoped by `user_id` from the session, never from the LLM.
- No citation, no claim: answers and findings must cite chunk ids that exist; otherwise drop them.
- Tools never raise to the agent: return `ToolResponse(ok=False, error=ToolError...)`.
- Irreversible actions (`record_decision`) are gated in tool code, not in prompts.
- Guards live in code around model calls, never in prompt files; any new pattern must pass the dev-document false-positive test (`tests/test_guards.py`). Feedback and corrections are never read into prompts.
- Held-out eval cases (`evaluation/dataset/heldout/`) never feed prompts, exemplars or tuning.
- Never commit `.env` or keys; gitleaks runs in pre-commit and CI.
- Every reported number must regenerate from one command with a fixed seed.
- Results are append-only: experiment scripts refuse to overwrite an existing results file or prompt version; never bypass with `--overwrite` to replace evidence.
- Infrastructure failures (timeouts, refused connections) count as failed cases in every headline metric; never drop them to raise a score.
- Quote numbers only from `docs/results.md` (regenerate with `python -m scripts.results_report`); fake-model and simulated results are pipeline checks, never model performance.

## Gotchas
- Windows Ollama (native app) holds port 11434 and blocks the compose `ollama` service: quit it, including the tray app, before `docker compose up`.
- Git Bash rewrites `/srv`-style paths in `docker compose exec -w /srv`: prefix with `MSYS_NO_PATHCONV=1`.
- The production image has no pytest, so `tests/conftest.py` helpers can't be imported inside containers.
- First answer on CPU takes 30–60 s while the model loads.
