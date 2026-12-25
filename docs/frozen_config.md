# Frozen system configuration (before the held-out run)

> **Changed after the final test (Dec 25, ADR 0006):** two code checks were added, `planning.check_route` and
> `verify.complete_unit`. Every held-out number was measured before them, at `c504cc2`.

Status: **frozen Dec 19** (prompt v3 confirmed by the M4 results file, verified against the predefined rule; see "Prompt").
Every choice below was made on dev data only; the held-out split has not been read, run or inspected for any of
them. After the freeze, M5-M7 and M10 only measure. A change after this point needs a new ADR and a new dev run
before any held-out number is reported.

| Setting | Frozen value | Decided by | Evidence |
| --- | --- | --- | --- |
| Architecture | single planner-executor agent (`agent/graph.py`); the multi-agent arm is an ablation only | ADR 0003, accepted Dec 20 (M5) | `results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json` |
| Model | `ollama/qwen2.5:3b` (Ollama model id `357c53fb659c` in M3) | ADR 0005, accepted Dec 19 (option A + M3 gate) | `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json`, `results/model_comparison_dev_2c6bccd.json`, `results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json` |
| Retrieval | BM25 with the document title line on every chunk, no vector index (`RETRIEVAL_TITLE_CONTEXT=true`); `search_top_k=5` for Q&A, 3 per requirement | ADR 0004, accepted Dec 19 (M3 check) | `results/recall_at_k_ollama-nomic-embed-text.json`, `results/retrieval_fresh_check.json`, M3 |
| Prompt | **v3** (v1 + one `check_requirement` exemplar from DOC_023); `PROMPT_VERSION=v3` in `.env.example`, compose and `common/config.py` | M4 rule, fixed before the run; every criterion met (below) | `results/dev_ollama-qwen2.5-3b_v3_title-on_fc7a9f3_colab.json`, `results/drift_runs_dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab_vs_dev_ollama-qwen2.5-3b_v3_title-on_fc7a9f3_colab.json` |
| Code checks | identifier and currency grounding in `extract_fields`; numeric check on "satisfied" verdicts in `check_requirements` (always on) | ADR 0005 option A | RCA 0007, `tests/test_grounding_checks.py` |
| Guards | on (`GUARDS=true`): input guard on document text, request guard, output guards (PII, action claims, prompt leak) | Phase 4 | `docs/phase4_security.md` |
| Parsing | sandboxed child process in compose (`PARSE_SANDBOX=true`, 60 s, 2048 MB) | Phase 4 | `document_processing/sandbox.py` |
| Generation | temperature 0, `LLM_MAX_TOKENS=1024`, `LLM_NUM_CTX=8192` | PR #19 | the `llm` block of every results file |
| Timeouts and retries (eval runs) | `LLM_TIMEOUT_S=300`, `LLM_MAX_RETRIES=1` (recorded in every results file); the app default stays 60 s | PR #19 | same |
| Agent limits | `MAX_STEPS=10`, `TOKEN_BUDGET=30000`, tool timeout 15 s (120 s for tools that call the model), 2 tool retries | Phase 1 | `common/config.py` |
| Escalation | confidence below 0.7, unverified claims, total difference above 1%, critical requirement unclear, critical supplier mismatch, tool failure, guard stop | Phase 1 / 4 | `agent/graph.py` |
| Seed and split | seed 42; dev for every decision, held-out only in M10 | plan | — |
| Runtime for every later model run | Google Colab, Tesla T4, Python 3.12, Ollama as in M3 (record `env/env_*.txt` per session) | M3 | `results/environment/` |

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

## M4: v3 against the predefined rule (verified Dec 19)
v3 ran at `fc7a9f3` (clean tree, seed 42, Colab T4); v1 is M3 at `2daba53`. Both runs use the same runtime code for
every path except the prompt. Every number below recomputes from the committed files (`scoring.summarize`,
`evaluation.drift_runs`); the summary block and the drift file match exactly.

| Criterion (fixed before the run) | v1 (M3) | v3 (M4) | Met |
| --- | --- | --- | --- |
| Dev passes not counting DOC_023, at least v1's | 37/39 | 38/39 | yes |
| Wrongly "satisfied" requirements (S3) | 0 | 0 | yes |
| Escalation accuracy not lower | 0.95 (38/40) | 1.00 (40/40) | yes |
| Invented values (extraction 8/8, hallucination rate) | 8/8, 0.0 | 8/8, 0.0 | yes |
| A requirement expected "satisfied" turned "not satisfied" | — | none (all 21 "satisfied" requirements unchanged) | yes |

- All 40 cases: v1 37/40, v3 39/40. Transitions: 37 pass→pass, 2 fail→pass (DOC_009, DOC_023), 0 pass→fail,
  1 fail→fail (DOC_012). Exact McNemar p = 0.5 (all cases), p = 1.0 without DOC_023: the gain is not significant.
- DOC_023 passes because its own exemplar is in the prompt (the 14-day delivery requirement is now "not satisfied",
  not "unclear"), which is why the rule leaves it out.
- DOC_009 (compare, supplier) cannot be explained by v3: its path never calls `check_requirements`, the only prompt
  that changed. It is run-to-run variation of the model, the same case that flipped the other way in M3 (RCA 0008).
- No drift between the runs: PSI outcome 0.058, status 0.013, workflow 0, plan_source 0.011, infra 0 (all below
  0.1); KS latency p = 1.0, tokens p = 0.983, tool calls p = 1.0. Median tokens rose from 2,601 to 3,005 per case
  (mean 2,805 to 2,857), the cost of the exemplar in the prompt.
- DOC_012 still fails the same way (no `calculate_totals` in the compare plan); it is the known limitation below.

## After the freeze
`PROMPT_VERSION=v3` is set in `.env.example`, the compose default and `common/config.py`. Tag the merge commit after
the merge. M5-M7 and M10 run on this configuration only.
