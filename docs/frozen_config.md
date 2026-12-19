# Frozen system configuration (before the held-out run)

Status: **frozen except the prompt version**, which waits for verification of the M4 results file (see "Prompt").
Every choice below was made on dev data only; the held-out split has not been read, run or inspected for any of
them. After the freeze, M5-M7 and M10 only measure. A change after this point needs a new ADR and a new dev run
before any held-out number is reported.

| Setting | Frozen value | Decided by | Evidence |
| --- | --- | --- | --- |
| Model | `ollama/qwen2.5:3b` (Ollama model id `357c53fb659c` in M3) | ADR 0005, accepted Dec 19 (option A + M3 gate) | `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json`, `results/model_comparison_dev_2c6bccd.json`, `results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json` |
| Retrieval | BM25 with the document title line on every chunk, no vector index (`RETRIEVAL_TITLE_CONTEXT=true`); `search_top_k=5` for Q&A, 3 per requirement | ADR 0004, accepted Dec 19 (M3 check) | `results/recall_at_k_ollama-nomic-embed-text.json`, `results/retrieval_fresh_check.json`, M3 |
| Prompt | **v3 if the M4 file confirms the predefined rule** (v1 + one `check_requirement` exemplar from DOC_023); otherwise v1 | M4 rule in `docs/experiments/runbook_colab.md` | M4 file **not yet committed** (`results/dev_ollama-qwen2.5-3b_v3_title-on_<sha>_colab.json`) |
| Code checks | identifier and currency grounding in `extract_fields`; numeric check on "satisfied" verdicts in `check_requirements` (always on) | ADR 0005 option A | RCA 0007, `tests/test_grounding_checks.py` |
| Guards | on (`GUARDS=true`): input guard on document text, request guard, output guards (PII, action claims, prompt leak) | Phase 4 | `docs/phase4_security.md` |
| Parsing | sandboxed child process in compose (`PARSE_SANDBOX=true`, 60 s, 2048 MB) | Phase 4 | `document_processing/sandbox.py` |
| Generation | temperature 0, `LLM_MAX_TOKENS=1024`, `LLM_NUM_CTX=8192` | PR #19 | the `llm` block of every results file |
| Timeouts and retries (eval runs) | `LLM_TIMEOUT_S=300`, `LLM_MAX_RETRIES=1` (recorded in every results file); the app default stays 60 s | PR #19 | same |
| Agent limits | `MAX_STEPS=10`, `TOKEN_BUDGET=30000`, tool timeout 15 s (120 s for tools that call the model), 2 tool retries | Phase 1 | `common/config.py` |
| Escalation | confidence below 0.7, unverified claims, total difference above 1%, critical requirement unclear, critical supplier mismatch, tool failure, guard stop | Phase 1 / 4 | `agent/graph.py` |
| Seed and split | seed 42; dev for every decision, held-out only in M10 | plan | — |
| Runtime for every later model run | Google Colab, Tesla T4, Python 3.12, Ollama as in M3 (record `env/env_*.txt` per session) | M3 | `docs/experiments/runbook_colab.md` |

Not frozen by this record: the LLM judge's prompt (v1 unless kappa < 0.6, `evaluation/judge/README.md`), which
grades outputs and changes no system behaviour.

## Known limitations at the freeze (not tuned away)
- **DOC_012** (invoice vs PO with an arithmetic error): the model's compare plan leaves out `calculate_totals`, and
  plan validation adds it only to extract plans, so the arithmetic error cannot be found (RCA 0006 R2; same with
  Llama and with Qwen in every run). By the team's decision it is not tuned further to reach 100% on dev; it is
  reported as a known limitation and stays a failed case in every headline number.
- **Direction of numeric requirements is not interpreted in code**: a contradicted requirement comes back
  "unclear" and escalated, not "not satisfied" (DOC_023 under v1). Safe, but scored as a failure where the ground
  truth says "not satisfied".
- **Text fields other than identifiers and currency are not grounded**: a supplier the model leaves out is not
  filled from the printed line (RCA 0008, DOC_009 in M3).
- **Dev scores of the frozen configuration are optimistic**: several fixes and the v3 exemplar came from dev
  failures. Held-out (M10) is the unbiased measure.

## When the prompt is confirmed
Set `PROMPT_VERSION` in `.env.example` and the compose default to the frozen version, record the M4 file here, and
tag the merge commit after the merge (`docs/merge_order.md`, step 5).
