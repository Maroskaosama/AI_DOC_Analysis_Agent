# Experimental report (draft)

**Status, Dec 19 2026: draft.** Real-model numbers marked "reported" come from the team's local runs and are
quoted as reported until their results files are committed; the final report quotes only numbers that
regenerate from a committed file with one command (`scripts/results_report.py` on the Phase 5 branch builds
`docs/results.md` from those files). Fake-model and simulated numbers are never presented as model performance.

## 1. Questions

| # | Question | Rubric | Status |
| --- | --- | --- | --- |
| Q1 | How well does the agent do the four workflows on the 40 dev cases with a local 3B model? | C2, C9 | Llama 3.2 3B done (reported); Qwen 2.5 3B running |
| Q2 | Which local model should the agent use (quality, latency, cost)? | C2 | waits for Qwen on the same commit |
| Q3 | Did the eval hardening and the smoke-test fixes change the outcome of a full run? | C9, C11 | configuration before/after below; attribution not claimed |
| Q4 | Why do the remaining cases fail? | C11 | RCA 0006 framework; per-case causes wait for the results file |
| Q5 | Does prompt v2 (exemplars + Reflexion lessons) help on held-out? | C7 | waits for a real-model dev run to build v2 from, then `make learning` |
| Q6 | Retrieval quality (recall@k) | C6 | offline BM25 done; real-embedding run pending |

## 2. Setup

- **Cases:** 40 dev cases (16 invoice comparison, 8 extraction, 8 requirement check, 8 Q&A), 20 held-out cases
  untouched until the final run. Case format, ground truth, scorer and eval configuration are frozen until both
  3B runs on `2c6bccd` are done.
- **Metrics** (`evaluation/README.md`): pass rate (task success and right escalation), task success, routing,
  escalation accuracy, tool recall/precision, parameter accuracy, requirement coverage, hallucination rate,
  latency p50/p95, tokens and cost per task. Every case is classified `pass`, `wrong_answer`, `infra_failure`
  or `agent_error`; **infrastructure failures count as failed cases in every headline metric**.
- **Runtime:** Ollama in Docker Compose on the team laptop, CPU only; one request and one model at a time,
  context 8192, generation capped (PR #19). Seed 42, prompt v1.
- **Reproduce:** `make compare-models MODELS="ollama/qwen2.5:3b ollama/llama3.2:3b"` or one model with
  `docs/experiments_windows.md`; resumable with `make eval-resume RUN=<run_id>`.

## 3. Results

### 3.1 Reference: the fake model (not model performance)
Deterministic keyword stand-in for CI: 32/40 dev (80%), tool recall 0.95 (`results/baseline.json`). It is the
regression gate, not a result about any model.

### 3.2 Development smoke tests (4 cases, not benchmarks)
qwen2.5:1.5b on PR #19 code: 1/4. llama3.2:3b on PR #20 code: 4/4. Used to find failure modes (RCAs 0002-0004),
never as a performance number. Details: `evaluation/README.md`.

### 3.3 Llama 3.2 3B, full dev run at `2c6bccd` (reported)

| Metric | Value |
| --- | --- |
| Pass rate / task success | **70.0% (28/40)**, 95% Wilson interval 54.6% to 81.9% |
| Routing accuracy | 90% |
| Escalation accuracy | 95% |
| Tool recall / precision | 80.63% / 83.25% |
| Parameter accuracy | 71.91% |
| Requirement coverage | 100% |
| Latency p50 / p95 per case | 139.6 s / 646.4 s |
| Outcomes | 28 pass, 10 wrong answers, 2 infrastructure failures, 0 agent errors |
| Cost | $0 (local) |

Results file: `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (to commit). Per-scenario rates, tokens and
hallucination rate are in that file and go here once it is committed.

### 3.4 Before and after: overnight run vs the current configuration (Q3)

| | Overnight run (code before PR #19) | Full run at `2c6bccd` |
| --- | --- | --- |
| Pass rate | 17.5% (7/40), 95% CI 8.7% to 32.0% | 70.0% (28/40), 95% CI 54.6% to 81.9% |
| How it ended | timeouts, then refused connections | all 40 cases served; 2 infrastructure failures |
| Failure breakdown | not classified by that code | 10 wrong answers, 2 infrastructure, 0 agent errors |

The difference is larger than the sampling noise of 40 cases (intervals do not overlap; unpaired Fisher exact
p ≈ 4e-6). It is a comparison of **two configurations**: between them the harness was hardened (PR #19) *and*
the agent was changed (PR #20: grounded amounts, repetition recovery, full requirement coverage), and the
machine state may differ. We therefore do not attribute the gain to the hardening, or to any single change.
Four of the 40 cases (DOC_001, DOC_016, DOC_020, DOC_025) were the smoke-test cases the PR #20 fixes came from,
so the rate on the other 36 is the fairer number for the fixes; it comes from the per-case file. Full analysis,
the paired test that needs both files, and an optional three-arm ablation that would attribute the gain:
`docs/experiments/llama_before_after.md`.

### 3.5 Qwen 2.5 3B, same commit — pending
Running on the team laptop. Same table as 3.3.

### 3.6 Model comparison (Q2) — pending
`python -m evaluation.compare_models --from <llama>.json <qwen>.json`: refuses runs from different commits,
seeds, cases or prompt versions, so both files must be from `2c6bccd`. Then a paired view of the cases each
model fails (`make drift-runs`), and the model-choice ADR.

### 3.7 Failure analysis (Q4)
RCA 0006 (`docs/rca/0006-llama-dev-failures-2c6bccd.md`): triage of the 12 failed Llama cases by first failing
stage (`make triage RUN=...`), then root cause per case from traces and documents, with the taxonomy
infrastructure / model (routing, planning, arguments, reading, generation) / tool / escalation policy / case
question. No root cause is stated yet. The 2 infrastructure failures also feed RCA 0001 (overnight run).

### 3.8 Learning (Q5), retrieval (Q6), ablation, red team
Unchanged from `evaluation/README.md` (Phase 2) and `docs/phase4_security.md`; each still needs its real-model
run.

## 4. Threats to validity

- **One run per case.** No pass^k yet. Temperature is 0, but CPU inference, context trimming and retries after timeouts can still change an answer between runs. Phase 5
  repeats the final runs.
- **40 cases.** A 95% interval is about ±13 points around 70%; two models within ~10 points are not
  distinguishable without a paired test.
- **Dev cases used for development.** Four dev cases drove the PR #20 fixes; held-out is the unbiased test.
- **Laptop CPU.** Latency is this machine's, not a server's; infrastructure failures depend on memory and load.
- **Before/after confounded** (3.4).
- **Numbers reported, files not yet committed.** Until committed, nothing here regenerates from one command.

## 5. Next steps

1. Commit the Llama results file (and the overnight file, if it still exists).
2. Finish Qwen 2.5 3B on `2c6bccd`; fill 3.5 and 3.6; write the model-choice ADR.
3. Run the RCA 0006 triage and per-case analysis on both models; only then change code or prompts (new prompt
   version, never v1 in place).
4. Build prompt v2 from the chosen model's dev failures and run `make learning` on held-out.
