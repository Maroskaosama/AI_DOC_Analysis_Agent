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

## Results

All numbers are in [`docs/results.md`](docs/results.md), generated from the files under `results/` by
`python -m scripts.results_report`. Real-model results and fake-model / simulated results are in separate
sections: the fake model is a deterministic stand-in for tests and CI, and its numbers are never model
performance. Every results file stores the command, commit, seed and model that produced it, and results are
append-only (a script refuses to overwrite an existing file).

## Submission and demo

| What | Where |
|---|---|
| Rubric C1-C13, must-haves and live checks mapped to evidence | [`docs/submission/rubric_evidence.md`](docs/submission/rubric_evidence.md) |
| Every remaining local experiment (one runbook, PR #23) and the Phase 5 checks around the merge | [`docs/experiments/runbook_windows.md`](docs/experiments/runbook_windows.md), [`docs/submission/runbook_windows.md`](docs/submission/runbook_windows.md) |
| 15-minute demo with the five live checks | [`docs/submission/demo_checklist.md`](docs/submission/demo_checklist.md) |
| Security verification (secret scans, control tests, sandbox) | [`docs/submission/security_verification.md`](docs/submission/security_verification.md) |

```bash
make verify                     # must-haves, score caps and C1-C13 evidence (python -m scripts.verify_submission)
make final-eval FINAL_MODEL=ollama/qwen2.5:3b     # C9 held-out, 5 runs per case, resumable (after the freeze)
scripts/clean_machine_check.sh --fake             # fresh clone -> docker compose up -> cited answer (PowerShell: .ps1 -Fake)
```

## Status

Phases 0-2 are merged (foundation, the four workflows with guards and escalation, the 60-case evaluation with
CI gate). Phase 3 (observability, simulator, judge, ablation) and Phase 4 (security, RCAs, drift, shadow) are
in open pull requests; Phase 5 adds the submission checks above. What is done, what needs a local real-model
run and what needs people: [`docs/submission/README.md`](docs/submission/README.md).

Real-model evaluation on a laptop: `make llm-check MODEL=...`, then `make eval MODEL=...`. Runs checkpoint every
case and resume with `make eval-resume RUN=<run_id>`, and they never overwrite earlier results.
