# AI Doc: Agentic Document Analysis and Verification

An agent that reads invoices, purchase orders, delivery receipts and contracts (PDF, DOCX, XLSX),
answers questions with page citations, compares documents, extracts fields and
checks requirements, escalating uncertain findings to a human.

Built for the Agentic AI capstone. Models are free and open source, served locally by Ollama.

## Run it

Give Docker at least 6 GiB of memory for the real model. That is an estimate; it is tested with 9.6 GiB, and it did not succeed on a
laptop with 3.7 GiB ([deployment evidence](docs/deployment_evidence.md)).

```bash
docker compose up         # no API keys and no .env needed; the first start downloads both models (~4 GB)
```

| What | Where |
| --- | --- |
| App (Streamlit) | http://localhost:8501 |
| Grafana (traces, logs, metrics) | http://localhost:3000 (admin / admin) |
| MCP tool server | `http://mcp:8000/mcp`, inside compose only |

Switch model: `LLM_MODEL=ollama/llama3.2:3b docker compose up`. To change other settings, copy `.env.example` to `.env`.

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

## Requirements and evidence

| Criterion | Where |
|---|---|
| C1 Use case | [`docs/use_case.md`](docs/use_case.md): measured human baseline, why an agent, four scenarios with targets |
| C2 Design | [`docs/adr/`](docs/adr/), model comparison in [`docs/results.md`](docs/results.md) |
| C3 UX | `app/`, [`docs/user_study_report.md`](docs/user_study_report.md) (six users) |
| C4 Tools | `mcp_server/`, `agent/mcp_client.py` |
| C5 Orchestration | `agent/graph.py`, `agent/planning.py`, [ADR 0001](docs/adr/0001-planner-executor.md) |
| C6 Memory | `mcp_server/retrieval.py`, `common/db.py`, [`docs/experiments/c6_retrieval.md`](docs/experiments/c6_retrieval.md) |
| C7 Learning | `evaluation/exemplars.py`, `agent/prompts/v3/`, held-out v1 against v3 in [`docs/results.md`](docs/results.md) |
| C8 Multi-agent | `agent/multi_agent.py`, [ADR 0003](docs/adr/0003-single-vs-multi-agent.md) |
| C9 Validation | [`evaluation/`](evaluation/README.md) (60 cases), `tests/test_hallucination.py`, `tests/test_fuzz.py`, [CI blocks a regression](docs/ci_regression_evidence.md). Judge against human labels: kappa 0.8936 ([protocol](docs/experiments/m7_followup_protocol.md), [first study](docs/experiments/m7_judge_kappa.md)) |
| C10 Monitoring | `common/telemetry.py`, `monitoring/`, `simulator/`, [`docs/phase3_observability.md`](docs/phase3_observability.md), [`docs/experiments/m9_simulation.md`](docs/experiments/m9_simulation.md) |
| C11 Improvement | [`docs/rca/`](docs/rca/README.md) (11 analyses), `agent/prompts/v1` to `v3`, `evaluation/shadow_report.py` |
| C12 Security | [`security/threat_model.md`](security/threat_model.md), `common/guards.py`, [`docs/phase4_security.md`](docs/phase4_security.md), [`docs/security_verification.md`](docs/security_verification.md) |
| C13 Human-agent | `common/approval.py`, `record_decision` in `mcp_server/tools.py`, escalation rules in `agent/graph.py` |

Presentation: [`docs/presentation/AI_Doc_presentation.pdf`](docs/presentation/AI_Doc_presentation.pdf).
Final report: [`docs/AI_Doc_Capstone_Report.pdf`](docs/AI_Doc_Capstone_Report.pdf). Detailed experiment notes:
[`docs/experiments/report_draft.md`](docs/experiments/report_draft.md). Deployment and hardware:
[`docs/deployment_evidence.md`](docs/deployment_evidence.md).

```bash
make final-eval FINAL_MODEL=ollama/qwen2.5:3b     # held-out, 5 runs per case, resumable
scripts/clean_machine_check.sh --fake             # fresh clone -> docker compose up -> cited answer (PowerShell: .ps1 -Fake)
```

## Status

The agent was frozen at the tag `final-freeze` for the final test (18 of 20 held-out cases). Two code checks were added
after it, for the two missed cases: [ADR 0006](docs/adr/0006-routing-and-unit-checks.md).

Real-model evaluation on a laptop: `make llm-check MODEL=...`, then `make eval MODEL=...`. Runs checkpoint every
case and resume with `make eval-resume RUN=<run_id>`, and they never overwrite earlier results.
