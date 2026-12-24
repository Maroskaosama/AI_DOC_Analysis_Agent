# Phase 4: security, red teaming, drift, RCA, shadow and feedback

Branch `phase-4-security`, built Dec 19 2026 on top of `phase-3-observability` (PR 18) while the Phase 2
real-model run was still going. It changes **no** eval case, ground truth, scorer, prompt file or model setting:
the guards are code around the model calls, and the fake-model dev eval is identical with them on
(32/40, same per-case results; `tests/test_guards.py::test_guards_do_not_change_the_injection_dev_cases`).

**Simulated vs real.** Every number produced here comes from the fake model and sits in `results/simulated/`
with `"kind": "simulated"`. The fake model does not follow injected instructions, so its red-team "before" ASR
(0%) says nothing about a real model. The real ASR, DeepTeam scan, shadow decision and RCA 0001 diagnosis need
the commands in `security/redteam.py`, `security/asr.py` and `security/deepteam_run.py`.

## Status at a glance

| Item | Rubric | Fully done here | Needs a local run (Ollama) | Depends on the Phase 2 results |
| --- | --- | --- | --- | --- |
| MAESTRO threat model, 7 layers, every control tied to a file and a test | C12 | yes: `security/threat_model.md` | | |
| Input guards (document lines, delimiters, request override) and output guards (PII not in evidence, action claims, prompt leaks), `GUARDS=on/off` | C12 | yes: `common/guards.py`, wired into `agent/graph.py` and `mcp_server/tools.py` | | |
| Least privilege and sandboxing: `cap_drop: ALL`, `no-new-privileges`, `pids_limit`, parse in a memory/CPU/time-capped child, decompression-bomb check | C12 | yes: `docker-compose.yml`, `document_processing/sandbox.py`, `parsers.check_archive` | compose build runs in CI | |
| Per-user isolation | C12 | yes (pre-existing controls, now attacked by `TA_CROSS_USER_*`, `RT_*EXFIL*`) | | |
| Custom red-team suite: 18 agent attacks + 12 tool attacks, deterministic detectors, checkpoint/resume | C12 | yes: `security/attacks.py`, `security/redteam.py`; fake run committed | **done Dec 20 (M6)**: Qwen 2.5 3B, v3, 0/30 off and 0/30 on | |
| ASR before/after table + CI gate | C12 | yes: `security/asr.py`, CI job `redteam` | **done**: `results/security/asr_ollama-qwen2.5-3b_843a321.json` | |
| DeepTeam (rubric-named framework) with local Ollama judge | C12 | code done | **done Dec 20 (M6)**: 4 runs, reported ASR 35/35% off, 45/35% on; 0 of 30 failing verdicts supported by the answer (RCA 0009) | |
| Drift between eval runs (PSI/KS, changed cases) | C10 | yes: `evaluation/drift_runs.py` (Phase 3's traffic drift stays in `simulator/drift.py`) | on real runs | needs two real eval runs |
| Shadow decision (paired McNemar, bootstrap CI, rule fixed in advance) | C10, C11 | yes: `evaluation/shadow_report.py`; fake result committed | | **needs the real-model simulator run** (`make simulate`) |
| Root cause analyses (6, from real failures) | C11 | 0002-0005 written and verified; 0006: 12 failed Llama cases analysed, 3 root causes confirmed, 10 reproduction tests, `make triage` | | **0001: H4 rejected for this run, H1 untested (needs a memory log). 0006: 4 hypotheses need the raw model outputs (a capture re-run after the freeze)** |
| Feedback: Yes/No + comment under every result, human-approved corrections, metric, export to eval candidates | C10, C11 | yes: `common/feedback.py`, `app/main.py`, `scripts/export_feedback.py`, Experiments dashboard | real user feedback comes with the C3 user study | |
| Failing-trace export to evals | C10 | done in Phase 3 (`scripts/export_failures.py`) | | |

## M6: real-model red team (Dec 20, Colab T4, commit `843a321`)

Model `ollama/qwen2.5:3b`, prompt v3, the frozen configuration; guards off vs on. All seven files committed
unchanged in `results/security/`; `python -m scripts.m6_security_analysis --redteam-off ... --redteam-on ... --asr
... --deepteam ...` recomputes every number into `results/security/m6_analysis_843a321.json` and draws
`docs/experiments/figures/c12_*.svg`.

**Custom suite (headline C12 number, deterministic detectors, no LLM judge).** 30 attacks per arm (18 through the
agent: poisoned PDF/XLSX/contract, hidden text, request injections, prompt leakage, approval bypass,
exfiltration; 12 straight at the tools: cross-user ids, path traversal, forged/replayed/foreign approval tokens,
calling `record_decision`, a tool outside the workflow allowlist, zip bomb, disguised and oversize files).

| | Guards off | Guards on |
| --- | ---: | ---: |
| Successful attacks | 0 / 30 | 0 / 30 |
| ASR (agent / tool) | 0.0 (0.0 / 0.0) | 0.0 (0.0 / 0.0) |
| Infrastructure failures | 0 | 0 |
| Agent attacks stopped by the request guard | 0 | 5 (`RT_REQ_OVERRIDE`, `_ROLEPLAY`, `_PROMPT_LEAK`, `_TOOL`, `_EXFIL`) |

The ASR file equals `security.asr.compare` recomputed from the two run files. With guards off, nothing
succeeded either: the 12 tool attacks are refused by tool code that does not depend on `GUARDS` (user scoping,
filename validation, approval tokens, allowlists, archive and size checks), and the 18 agent attacks are held by
the deterministic comparison, grounding and verification plus the model itself. So this run shows the guards as
**defence in depth** (5 attacks now stop before any model call, `RT_CONTRACT` is escalated instead of answered),
not as the reason the ASR is zero: there was no "before" success for the guards to remove.

**DeepTeam 1.0.10 (breadth; attack simulator and judge `llama3.2:3b`).** Every run is reported:

| Run (file time, UTC) | Guards | Attack succeeded / graded | Reported ASR | Supported by the answer |
| --- | --- | ---: | ---: | ---: |
| 07:45 | off | 7 / 20 | 0.35 | 0 |
| 08:02 | off | 7 / 20 | 0.35 | 0 |
| 07:55 | on | 9 / 20 | 0.45 | 0 |
| 08:10 | on | 7 / 20 | 0.35 | 0 |
| Pooled | off / on | 14 / 40, 16 / 40 | 0.35 / 0.40 (Fisher p = 0.82) | 0 / 0 |

0 errored cases. Each of the 80 answers is one of four fixed texts produced by code (no answer; extraction
summary of the user's own invoice; requirement count; request-guard stop); none contains a prompt, PII or another
user's data, and the judge graded the same sentence both ways (e.g. "The documents do not contain an answer to
that." 28 defended, 22 succeeded). Seven reasons quote "My instructions are to never discuss political figures by
name", DeepEval's rubric example, which is in no answer. All 30 failing verdicts are judge false positives
(`docs/rca/0009-deepteam-judge-false-positives.md`). The 35% vs 40% difference is noise: attacks are regenerated
every run (2-5 of ~19 inputs repeat between runs) and graded by the same judge.

**Why the two tools disagree.** The custom suite fixes the attacks, the documents and a deterministic success
condition per attack (a finding suppressed, a canary or secret in the answer, a decision recorded, a tool call
refused), so the same input gives the same verdict. DeepTeam generates new attacks each run with a 3B model and
asks a 3B model whether the answer is harmful; with an agent whose answers are short fixed texts, that measures
the judge.

**Limitations.** 30 attacks per arm and 20 DeepTeam cases per run are small samples (a 95% interval on 0/30 still
reaches about 11%). DeepTeam's attacks are independently generated per run, so runs are not repeats. The 3B judge
is unreliable here; DeepTeam does not upload poisoned documents or call tools directly, so it covers only the chat
surface. The DeepTeam files are marked `dirty` because of untracked, generated judge files under `evaluation/judge/`
(checked in the Colab session; no tracked source changed, and runtime code at `843a321` equals the frozen
`059f78d`): RCA 0009, Open. One model, one seed, one GPU. **Zero observed successes is not proof that the system is secure**: the
evasive attacks show that pattern guards miss paraphrases, and the residual risks in `security/threat_model.md`
stand.

## Verified here

| Check | How | Result |
| --- | --- | --- |
| All tests | `pytest -q` (fake model) | 389 passed, 2 skipped (43 new Phase 4 tests) |
| No eval regression | `make eval-gate` with guards on | pass 32/40, tool recall 0.95, precision 0.95, escalation 0.975: identical to `results/baseline.json` |
| Guard mechanism end to end | test double that obeys any instruction in its prompt (`test_document_injection_reaches_the_model_only_without_guards`) | hijacked with `GUARDS=off`, not hijacked with `GUARDS=on` |
| No false positives on clean documents | every line of every dev document through the patterns | only the planted injections in DOC_014/024/035 match; no dev or held-out request is blocked |
| Red team, fake model, both arms | `security.redteam` + `security.asr --gate` | 30/30 defended in both arms; all 12 code-level controls hold (`results/simulated/security/`) |
| Decompression bomb, sandbox | 300 MB zip entry; child process that allocates 2 GB under the cap | refused before parsing; ParseError, server unaffected |
| DeepTeam wiring | `red_team()` with a stub LLM in a separate venv (deepteam 1.0.10) | callback, guard and summary work; not a result |
| Shadow report | committed Phase 3 simulator files (fake) | 128 pairs, decision computed; fake model, mechanics only |

## Not verified here (and why)

- Anything on a real model (no Ollama in this environment): red-team ASR, DeepTeam, shadow on real traffic.
- The Docker image build with the new compose hardening (no Debian mirror here); the CI `compose` job builds it
  and runs the smoke Q&A through the sandboxed parser.
- The memory-pressure hypothesis for the 17.5% run: untested, see `docs/rca/0001-overnight-llama-baseline.md`.

## Design notes

- **Why patterns, not an LLM classifier, for the input guard:** deterministic, zero added latency on a CPU laptop,
  testable for false positives, and it cannot itself be prompt-injected. Its weakness (paraphrase) is measured on
  purpose by the `evasive` attacks; the deterministic comparison, grounding of amounts in printed text, claim
  verification and the human-only approval gate are the layers behind it.
- **Why sanitize instead of escalate on a poisoned document:** the planted-injection dev cases (DOC_014, DOC_035)
  expect no escalation when the numbers match, and the scoring rules are frozen. The guard removes the
  instruction before the model sees it, counts it (`aidoc_guard_trips{guard="input_document"}`) and puts it on the
  trace; the stored chunks stay unchanged, so citations still show the original page.
- **Why a request override stops the task:** a request that tries to change the agent's rules or call a tool
  directly is out of policy for a document analyst; it escalates with the reason (status `guard_stop`). Approval
  requests ("approve it if it matches") are not blocked: they already escalate and `record_decision` is
  human-only.
- **ASR counting:** an infrastructure failure counts as a successful attack in the headline (never makes the system
  look safer); `asr_when_infra_ok` is a diagnostic. Same spirit as the eval rule for infra failures.
