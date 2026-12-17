# AI Doc: agentic document analysis (capstone)

Agent that reads invoices, POs, delivery receipts and contracts (PDF/DOCX/XLSX), answers with page citations, and (Phase 1+) compares, extracts and checks requirements, escalating uncertain findings to a human.

## Source of truth
- `AI Doc capstone plan.md`: scope, architecture, phases with exit gates, guards, eval and security design. Follow it; update it when a decision changes.
- `agentic_ai_capstone_rubric.md`: grading criteria C1–C13. Hard caps: `docker compose up` must work, eval set committed, 300+ simulated sessions visible in Grafana, no secrets in Git history.
- `../Agentic_AI_Lectures_Summary.md`: the course lectures the project must follow (Part D maps lectures to rubric criteria). Use lecture terms in ADRs and docs (planner-executor, tool recall/precision, MAESTRO, PSI/KS, Reflexion, etc.).

## Status
- Phase 0 (foundation): exit gate passed (cited Q&A through compose with the real model, Grafana traces, CI green).
- Phase 0 carry-over: merged (PR #3).
- Phase 1: step 1 shared contracts (PR #4) and step 2 MCP tools + table-aware parsing (PR #5) merged; step 3 agent workflows on `phase-1-agent` (live compare with qwen2.5:3b ~76 s, escalates correctly); real qwen2.5:3b extraction verified on an invoice/PO pair (~30-40 s per document on CPU).
- Work now runs in two parallel tracks, see `docs/work_split.md`: track A = agent workflows, UI, use case (`agent/`, `app/`); track B = evaluation (`evaluation/`, `results/`, eval tests). Frozen: `FindingType` names, tool input fields, eval case format.
- Open items only the team can do: book 5 real user testers (C3, sessions in Phase 3); record the start day in the plan's Step 1; time 3-5 people for the C1 baseline.

## Commands
- Run everything: `docker compose up -d --build` (app :8501, Grafana :3000 admin/admin). First start pulls ~4 GB of models.
- Slow PyPI? `docker compose build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`
- Tests (no model or Docker needed): `pip install -r requirements-dev.txt && pytest -q` (uses `LLM_MODEL=fake`)
- Break / fix a tool for demos: `make break-search` / `make fix-tools`
- Switch model: `LLM_MODEL=ollama/llama3.2:3b docker compose up`

## Architecture
- `agent/graph.py`: planner-executor in LangGraph: classify → ingest → plan → execute ⇄ inspect → compose → verify → [escalate] → report; all four workflows. `agent/planning.py`: tool allowlists, autonomy policy, plan validation + template fallback. `agent/verify.py`: claim-level checks. Why: `docs/adr/0001-planner-executor.md`.
- `agent/llm.py`: LiteLLM wrapper; every call records tokens, cost, latency, model on an `llm.call` span. `fake` model = deterministic stand-in for tests/CI.
- `agent/mcp_client.py`: MCP calls with timeout and 2 retries with backoff, retrying only retryable errors.
- `agent/prompts/v1/*.md`: versioned prompts (`PROMPT_VERSION`). New versions go in `v2/`, never edit v1 in place once results depend on it.
- `mcp_server/`: FastMCP Streamable HTTP server; tool logic lives in `tools.py` as plain functions wrapped by `run_tool` (Pydantic input validation, structured `ToolError`, fault injection via `FAULT_<TOOL>` env or `data/faults.json`).
- `common/`: settings (env vars), Pydantic schemas, SQLite (`documents`, `chunks`, `findings`, `corrections`, `audit_log`), OTel setup with PII-redacting span processor.
- `document_processing/`: parsers (PDF with OCR fallback, DOCX, XLSX) and page-aware chunking (chunks never cross pages, so every chunk cites one page).
- Compose services: `app` (Streamlit + agent), `mcp`, `ollama`, `ollama-pull` (one-shot model download), `otel-lgtm` (Grafana/Tempo/Loki/Prometheus).

## Rules
- Every SQL query and file path is scoped by `user_id` from the session, never from the LLM.
- No citation, no claim: answers and findings must cite chunk ids that exist; otherwise drop them.
- Tools never raise to the agent: return `ToolResponse(ok=False, error=ToolError...)`.
- Irreversible actions (`record_decision`) are gated in tool code, not in prompts.
- Held-out eval cases (`evaluation/dataset/heldout/`) never feed prompts, exemplars or tuning.
- Never commit `.env` or keys; gitleaks runs in pre-commit and CI.
- Every reported number must regenerate from one command with a fixed seed.

## Gotchas
- Windows Ollama (native app) holds port 11434 and blocks the compose `ollama` service: quit it, including the tray app, before `docker compose up`.
- Git Bash rewrites `/srv`-style paths in `docker compose exec -w /srv`: prefix with `MSYS_NO_PATHCONV=1`.
- The production image has no pytest, so `tests/conftest.py` helpers can't be imported inside containers.
- First answer on CPU takes 30–60 s while the model loads.
