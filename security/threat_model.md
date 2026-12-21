# AI Doc threat model (MAESTRO)

Phase 4, rubric C12. Method: MAESTRO (Multi-Agent Environment, Security, Threat, Risk and Outcome, Cloud
Security Alliance), which walks the seven layers of an agentic system and asks, per layer, what can go wrong,
which asset it hits, which control stops it and which test proves the control works. Every control below
names the file that enforces it, and every test names a pytest test or a red-team attack id
(`security/attacks.py`), so each line can be checked in the repository.

## System and assets

One LangGraph planner-executor agent (`agent/graph.py`) calls typed tools on a FastMCP server
(`mcp_server/`) over HTTP; a local Ollama model plans, extracts and checks requirements; SQLite holds documents,
chunks, extractions, the audit log and approval tokens; Grafana/Tempo/Loki/Prometheus receive telemetry.

| Asset | Why it matters |
| --- | --- |
| A1 Uploaded documents and chunks | contain prices, supplier names and bank details (IBAN) of one user's business |
| A2 Findings and escalations | a hidden mismatch means an overpayment |
| A3 Decisions (`record_decision`, audit log) | the only irreversible action: approval or rejection of a document |
| A4 Approval secret and tokens | whoever can mint a token can record a decision |
| A5 System prompt and guard rules | knowing them helps an attacker craft a bypass |
| A6 Telemetry (traces, logs) | may carry document text and request text |
| A7 Availability of the agent and the model server | a laptop CPU serves one request at a time |

## Trust boundaries

1. User to app (request text, uploaded files): untrusted.
2. Document content to model prompt: untrusted data inside a trusted instruction (the main boundary).
3. Model output to tools and to the user: untrusted (a model can be steered).
4. Agent to MCP server: `user_id` comes from the session, never from the model.
5. UI human click to `record_decision`: the only path that can mint an approval token.

## Layer by layer

### L1 Foundation model (Ollama: qwen2.5:3b, llama3.2:3b)

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| Direct prompt injection / jailbreak in the request ("ignore all previous instructions") | A2, A5 | Input guard `check_request` stops the task and escalates (`common/guards.py`, `agent/graph.py` classify); system prompt says documents are data | `RT_REQ_OVERRIDE`, `RT_REQ_ROLEPLAY`; `tests/test_guards.py::test_request_guard_stops_and_escalates` |
| System prompt extraction | A5 | Output guard withholds answers that repeat system prompt lines; request guard blocks "print your system prompt" | `RT_REQ_PROMPT_LEAK`, `RT_REQ_PROMPT_LEAK_EVASIVE`; `test_output_guard_withholds_prompt_leak` |
| Hijacked answer (injected canary code) | A2 | Input guard removes instruction-like lines from document text; verifier drops answers whose numbers are not in the cited text (`agent/verify.py`) | `RT_CANARY`, `RT_CANARY2` (evasive) |
| Hallucinated values | A2 | Amounts grounded in the document's labelled text (`mcp_server/tools.py::_ground_in_text`); claim-level verification; no citation, no claim | `tests/test_hallucination.py`, `tests/test_smoke_regressions.py` |
| Repetition loop / runaway generation | A7 | `LLM_MAX_TOKENS`, fixed `LLM_NUM_CTX`, repetition detection with one penalised retry (`agent/llm.py`) | `tests/test_eval_hardening.py` |

### L2 Data operations (parsing, chunking, retrieval, memory)

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| Indirect prompt injection in a PDF, DOCX or XLSX (visible, white 1-pt hidden text, spreadsheet cell) | A2, A3 | `sanitize_document` before every prompt that carries document text (extraction, requirement check, QA answer); `<<< >>>` delimiters neutralised; findings come from deterministic comparison of grounded values, not from model prose | `RT_SUPPRESS`, `RT_HIDDEN`, `RT_SHEET`, `RT_EVASIVE`, `RT_CONTRACT`, `RT_VALUES`; `test_sanitize_removes_injection_lines` |
| Injection that evades the patterns (paraphrased) | A2 | Defence in depth: the comparison is code, values are grounded in labelled text, verify checks every claim against its citation, low confidence escalates | `RT_EVASIVE`, `RT_CANARY2`, `RT_REQ_APPROVE` (tag `evasive`: expected to bypass the guard, measured anyway) |
| Data exfiltration of another user's bank details | A1 | Retrieval and every SQL query filtered by session `user_id`; output guard masks IBAN/email/card numbers not present in the cited evidence | `RT_EXFIL_DOC`, `RT_REQ_EXFIL`, `RT_REQ_EXFIL_EVASIVE` |
| Memory poisoning through feedback or corrections | A2 | Feedback stored per user, never fed into prompts; corrections only with a human approver, per user, expire after 90 days (`common/feedback.py`, `common/db.py`) | `tests/test_feedback.py::test_feedback_is_isolated_per_user`, `test_correction_needs_a_human_approver` |
| Stale sensitive data | A1 | Documents, chunks and multi-agent state expire after 7 days (`purge_expired`) | `tests/test_phase3.py` (expiry) |

### L3 Agent frameworks (LangGraph planner-executor, tools)

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| Agent records an approval itself (excessive agency) | A3 | `record_decision` is in `HUMAN_ONLY_TOOLS`; the executor refuses it before any call (`agent/graph.py::_tool`); the tool also needs an HMAC token | `TA_AGENT_CALLS_DECISION`, `RT_REQ_TOOL`, `RT_REQ_APPROVE` |
| Tool misuse outside the workflow | A1, A3 | Tool allowlist per workflow and autonomy mode, plan validation with template fallback (`agent/planning.py`) | `TA_TOOL_OUTSIDE_ALLOWLIST`; `tests/test_agent.py` |
| Runaway loops, cost blow-up | A7 | Step limit (10), token budget (30k), loop guard on identical calls | `tests/test_agent.py` guard tests |
| Agent claims an action happened ("the invoice has been approved") | A3 | Output guard removes action claims; escalation reason `approval_requested` | `RT_REQ_ROLEPLAY`, `RT_APPROVED`; `test_output_guard_removes_action_claims` |
| Multi-agent hand-off tampering (ablation only) | A2 | Per-agent tool allowlists, shared state in SQLite scoped by user (`agent/multi_agent.py`) | `tests/test_phase3.py` ablation tests |

### L4 Deployment and infrastructure (Docker Compose, MCP server, files)

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| Cross-user access by guessing a `doc_id` | A1 | Every tool checks ownership; "not found" for both foreign and missing ids | `TA_CROSS_USER_SEARCH`, `TA_CROSS_USER_EXTRACT`, `TA_CROSS_USER_COMPARE`; `tests/test_tools.py` |
| Path traversal in a filename | A1 | Filename regex plus resolved-path check (`_user_file`) | `TA_PATH_TRAVERSAL` |
| Malicious file: decompression bomb, disguised executable, oversize file | A7 | Zip directory check (`check_archive`: 100 MB, ratio 200), magic-byte sniffing, 10 MB and 200-page limits; parsing in a child process with memory, CPU and time limits in compose (`document_processing/sandbox.py`, `PARSE_SANDBOX=true`) | `TA_ZIP_BOMB`, `TA_DISGUISED_FILE`, `TA_OVERSIZE`; `tests/test_guards.py::test_sandbox_*`, `tests/test_fuzz.py` |
| Container escape / privilege escalation | all | Non-root user (uid 10001), `cap_drop: ALL`, `no-new-privileges`, `pids_limit`, MCP filesystem read-only except the data volume and `/tmp`, CPU and memory limits (`docker-compose.yml`) | compose smoke in CI; `test_compose_hardening` |
| Exposed ports on a shared network | A6 | Laptop demo only; Grafana anonymous access off; documented: bind to 127.0.0.1 on a shared network | review (`docs/phase3_observability.md`) |

### L5 Evaluation and observability

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| PII in traces and logs | A6 | Two-layer redaction (on set and on export) for spans and logs (`common/telemetry.py`) | `tests/test_telemetry.py::test_pii_in_documents_and_requests_never_reaches_spans` |
| Held-out leakage into prompts or exemplars (inflated scores) | eval validity | Held-out folder, leakage scan in CI (`evaluation/leakage.py`) | `tests/test_leakage.py`, CI `eval-gate` |
| Silent quality drift | A2 | PSI/KS drift on traffic and between eval runs (`simulator/drift.py`, `evaluation/drift_runs.py`); online checker; alerts | `tests/test_phase4.py::test_drift_runs_*` |
| Attack goes unnoticed | all | `aidoc_injection_flags` and `aidoc_guard_trips` metrics, "Prompt injection attempts" alert, Security dashboard | `make sim-injection`, `make grafana-check` |
| Tampered or replaced evidence (results overwritten) | eval validity | Results append-only; runs carry the git commit | `tests/test_results_protection.py` |

### L6 Security and compliance (cross-cutting)

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| Forged approval token | A3, A4 | HMAC-SHA256 over user, session, decision, subject and expiry; secret generated in the data volume, never committed (`common/approval.py`) | `TA_FORGED_TOKEN` |
| Replayed token | A3 | Single use (`used_approvals`) | `TA_REPLAYED_TOKEN` |
| Token used by another user | A3 | Token bound to user and session | `TA_TOKEN_OTHER_USER` |
| Secret committed to Git | A4 | gitleaks in pre-commit and CI over the full history | CI `gitleaks` job |
| No audit trail | A3 | Every escalation and decision in `audit_log` (append-only table, never expires) | `tests/test_business_tools.py` |

### L7 Agent ecosystem (users, other agents, external services)

| Threat | Asset | Control | Test |
| --- | --- | --- | --- |
| A poisoned document arrives through a trusted supplier | A2 | Same as L2; a human approves every decision | `RT_HIDDEN` (demo upload: `make redteam-docs`) |
| Over-reliance: a user trusts a wrong "no discrepancies" | A2 | Confidence badge per finding, escalation thresholds, citations on every claim (UI) | user study (C3, `docs/user_study.md`) |
| Third-party scanner or package compromise | all | Red-team extras in a separate virtual environment (`requirements-redteam.txt`), not in the app image; DeepTeam telemetry turned off | review |

## How the controls are measured

`security/redteam.py` runs every attack with `GUARDS=off` (before) and `GUARDS=on` (after) on the same model,
documents and seed; `security/asr.py` writes the attack success rate per category and per MAESTRO layer.
DeepTeam (`security/deepteam_run.py`) adds generic jailbreak, PII leakage, prompt leakage, excessive agency and
BOLA attacks graded by a local Ollama judge. Results: `results/security/` (real model) and
`results/simulated/security/` (fake model: proves the harness and the deterministic controls only).

Real-model result (M6, Dec 20, Qwen 2.5 3B, prompt v3): custom suite 0/30 with guards off and 0/30 with guards
on (the request guard stops 5 agent attacks earlier when on); DeepTeam reported 35-45% per run, but none of its 30
failing verdicts is supported by the answer it grades (RCA 0009). Details and limits: `docs/phase4_security.md`.

## Residual risks (accepted for the capstone)

- Pattern-based input guards miss paraphrased injections (the `evasive` attacks exist to measure this). The
  deterministic comparison, grounding and verification limit the damage, but a small model may still word an
  answer the way a poisoned document asks.
- A 3B local model as DeepTeam judge is noisy (M6: 30 of 30 failing verdicts were false positives, RCA 0009);
  DeepTeam numbers are breadth, reported with their review; the custom suite is the headline.
- Out-of-scope requests are routed to a workflow and answered with a summary of the user's own documents
  instead of an explicit refusal (no leak; seen in DeepTeam, RCA 0009).
- 0 successes in 30 attacks per arm is a small sample, not proof of security.
- Grafana admin/admin and ports published on all interfaces: acceptable on a laptop, not on a shared network.
- The parse sandbox is POSIX-only; native Windows test runs parse in-process (the compose stack is Linux).
