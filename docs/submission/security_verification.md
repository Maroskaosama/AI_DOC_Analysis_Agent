# Security verification (Phase 5)

What to run before submission to show that the security controls hold, and the evidence each check leaves. The
threat model and the measured attack success rate (ASR) before and after guards come from Phase 4
(`security/threat_model.md`, `results/security/`); this page is the final verification pass over the whole
system. Every check is a command or a test, not a claim.

## 1. No secrets in Git (must-have; a leak caps C12 at level 1)

| Check | Command | Expected |
|---|---|---|
| gitleaks over every commit on every ref | `docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:v8.21.2 detect --source /repo --log-opts=--all` | `no leaks found` |
| gitleaks in CI on every PR (full history) | CI job `secrets` (`fetch-depth: 0`) | green |
| gitleaks before every commit | `pip install pre-commit; pre-commit install` (`.pre-commit-config.yaml`) | commit blocked on a secret |
| no `.env`, key or credentials file ever committed, on any ref | `python -m scripts.verify_submission` (also CI job `submission`) | PASS |
| independent pattern scan of the full history (AWS, GitHub, OpenAI-style, Slack, Google keys, private keys) | same | PASS |
| `.env` ignored, only `.env.example` tracked, no variable needs a secret | same; `.env.example` | PASS |

No API keys exist in this project: models run in the local Ollama. The approval-token secret is generated at
runtime in the data volume and never committed (`tests/test_business_tools.py::test_approval_secret_is_generated_in_the_data_dir_not_committed`).

If a secret is ever found: rotate it first, then rewrite history (`git filter-repo`) before anything else is
pushed, and rerun the gitleaks command above.

## 2. Controls proven by tests (run `python -m pytest -q`)

| Control | Threat (MAESTRO layer) | Tests |
|---|---|---|
| Per-user isolation: every SQL query and file path scoped by the session `user_id`, never by the model | cross-user access (data operations) | `tests/test_tools.py::test_user_isolation`, `tests/test_business_tools.py::test_extract_rejects_unknown_kind_and_other_users_documents`, `::test_compare_input_and_isolation_errors`, `tests/test_eval_runner.py::test_cross_user_document_is_never_answered` |
| Irreversible action gated in tool code (signed human token) | approval bypass, unauthorized tool call (agent frameworks) | `tests/test_business_tools.py::test_record_decision_requires_a_token`, `::test_forged_or_mismatched_tokens_are_refused`, `::test_valid_token_records_once_in_the_audit_log`, `tests/test_workflows.py::test_record_decision_is_never_reachable_by_the_agent`, `::test_approval_request_escalates`, `tests/test_ui.py::test_approval_path_and_token_protections` |
| Tool allowlist per workflow and autonomy mode; invalid plans replaced | unauthorized tool call | `tests/test_workflows.py::test_manual_mode_only_plans`, `::test_an_invalid_model_plan_is_replaced_by_the_template` |
| No citation, no claim | hallucinated or injected claims (foundation model) | `tests/test_hallucination.py` (5 tests), `tests/test_workflows.py::test_a_finding_not_backed_by_its_citation_is_downgraded_and_escalated` |
| Malicious or malformed files: magic-byte sniffing, size/page limits, clean failures | malicious file (deployment) | `tests/test_tools.py::test_fake_pdf_rejected_by_magic_bytes`, `tests/test_fuzz.py` (truncated, random and flipped bytes, wrong extension, Hypothesis fuzz on every tool schema) |
| Step limit, loop guard, token budget | resource exhaustion (agent frameworks) | `tests/test_workflows.py::test_step_limit_stops_and_escalates`, `::test_loop_guard_skips_the_second_identical_call_and_stops_the_third`, `::test_token_budget_stops_the_task` |
| PII redacted before telemetry export | data leakage through observability (evaluation and observability) | `tests/test_redaction.py`, `tests/test_telemetry.py` (PR #18) |
| Held-out never in prompts or exemplars | evaluation integrity | `tests/test_leakage.py`, `python -m evaluation.leakage` |
| Prompt injection inside documents | document-borne injection (foundation model, data operations) | dataset cases DOC_014, DOC_024, DOC_035 (+ held-out); Phase 4 red-team suite (`security/attacks.py`, `security/redteam.py`) and `common/guards.py` tests (PR #22) |

## 3. Sandboxing and least privilege (inspect, then show)

| Control | Where | How to show it |
|---|---|---|
| MCP container read-only except the data volume and `/tmp` | `docker-compose.yml` (`read_only: true`, `tmpfs`) | `docker compose exec mcp touch /srv/x` fails with "Read-only file system" |
| CPU and memory limits on the tool server | `docker-compose.yml` (`cpus: 1.0`, `memory: 1g`) | `docker stats --no-stream` |
| Non-root processes | `Dockerfile` (`USER aidoc`, uid 10001) | `docker compose exec mcp id` prints uid=10001 |
| Grafana without anonymous admin | PR #18 (`GF_AUTH_ANONYMOUS_ENABLED=false`) | open Grafana in a private window: login page |
| Memory expiry: documents and chunks after 7 days, corrections after 90, every row scoped by `user_id` | `common/db.py` (`purge_expired`) | plan "Memory" section; called on MCP server start |

```powershell
docker compose exec mcp touch /srv/x          # expected: Read-only file system
docker compose exec mcp id                    # expected: uid=10001(aidoc)
docker stats --no-stream
```

## 4. Red teaming with before/after ASR (C12, Phase 4)

The rubric scores a measured attack success rate before and after mitigations, from a framework (Garak, PyRIT or
DeepTeam) plus the custom document-injection suite. Commands, runtimes and outputs are in the Phase 4 runbook
(`docs/phase4_runbook_windows.md`) and in the experiments runbook (`docs/experiments/runbook_windows.md`, M6). Fake-model pipeline checks are in `results/simulated/security/` and are not evidence.

**M6 result (real model, Qwen 2.5 3B, commit 843a321, runtime = frozen 059f78d; PR #23 f0a24d6).** Custom suite: 0/30 attacks succeed with guards off and 0/30 with guards on. DeepTeam: four runs reported 35% and 35% (guards off) and 45% and 35% (guards on); a review of all 30 failing verdicts found no real breach (every answer is one of four fixed code texts and the 3B judge graded identical text both ways), and ON vs OFF is noise (Fisher p = 0.82). Analysis: `results/security/m6_analysis_843a321.json` (`python -m scripts.m6_security_analysis`), `docs/rca/0009-deepteam-judge-false-positives.md`, `docs/phase4_security.md` (M6). Limits: small samples, regenerated DeepTeam attacks and an unreliable 3B judge, so this does not show the system is fully secure.

DeepTeam takes no seed (its 3B model writes new attacks every run), so its four files carry `seed: null` and are reported as separate runs, not repeats; `make verify` lists them as "not seedable by design" instead of failing the seed check. The custom suite is seeded (4242), and every C12 number recomputes from the stored files with `python -m scripts.m6_security_analysis`.

File layout of the real-model evidence:

- `results/security/redteam_<model>_guards-off_<sha>.json` and `..._guards-on_<sha>.json`
- `results/security/asr_<model>.json`: ASR per category, guards off vs on
- `results/security/deepteam_<model>.json`: framework run

`python -m scripts.verify_submission` turns these from PENDING to PASS once the files exist and are real-model runs.

## 5. Final sign-off

```powershell
python -m pytest -q
python -m scripts.verify_submission --final
docker run --rm -v "${PWD}:/repo" zricethezav/gitleaks:v8.21.2 detect --source /repo --log-opts=--all
```

All three green on the commit that is submitted, and the CI run of that commit green (jobs `secrets`,
`submission`, `tests`, `eval-gate`, `compose`, `clean-machine`).
