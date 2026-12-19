# AI Doc: Agentic Document Analysis and Verification

An agent that reads invoices, purchase orders, delivery receipts and contracts (PDF, DOCX, XLSX),
answers questions with page citations, and (from Phase 1) compares documents, extracts fields and
checks requirements, escalating uncertain findings to a human.

Built for the Agentic AI capstone. Models are free and open source, served locally by Ollama.

## Run it

```bash
cp .env.example .env      # no API keys needed
docker compose up         # first start downloads qwen2.5:3b and llama3.2:3b (~4 GB)
```

| What | Where |
| --- | --- |
| App (Streamlit) | http://localhost:8501 |
| Grafana (traces, logs, metrics) | http://localhost:3000 (admin / admin) |
| MCP tool server | http://localhost:8000/mcp (inside compose: `http://mcp:8000/mcp`) |

Switch model: `LLM_MODEL=ollama/llama3.2:3b docker compose up`.

## Develop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pip install pre-commit && pre-commit install   # blocks commits containing secrets
pytest -q                                      # uses LLM_MODEL=fake, no model needed
```

Demo helpers: `make break-search` makes `search_document` fail (watch retries and the failure card),
`make fix-tools` restores it.

## Layout

| Folder | Contents |
| --- | --- |
| `agent/` | LangGraph orchestrator, LLM wrapper (LiteLLM), MCP client with timeout and retries, versioned prompts |
| `mcp_server/` | MCP server (Streamable HTTP) and tool implementations, BM25 retrieval |
| `document_processing/` | PDF / DOCX / XLSX parsers and page-aware chunking |
| `common/` | Settings, Pydantic schemas, SQLite, OpenTelemetry, PII redaction |
| `app/` | Streamlit UI |
| `evaluation/dataset/` | `dev/` and `heldout/` cases (held-out never used in prompts or tuning) |
| `tests/` | Unit and agent tests |

## Status

Phase 0 (foundation): question answering with citations, two typed MCP tools, guards, telemetry wiring, compose, CI.
Phases 1 to 5: see the project plan.

Real-model evaluation on a laptop: `make llm-check MODEL=...`, then `make eval MODEL=...`. Runs checkpoint every
case and resume with `make eval-resume RUN=<run_id>`, and they never overwrite earlier results. Development smoke
tests so far are in `evaluation/README.md`. They are not benchmark results. The remaining Phase 2 experiments,
as Windows PowerShell commands: `docs/experiments_windows.md`.
