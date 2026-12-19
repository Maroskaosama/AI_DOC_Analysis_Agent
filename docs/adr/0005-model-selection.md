# ADR 0005: Qwen 2.5 3B as the production model

Status: **proposed** (Dec 19 2026). The team has selected Qwen 2.5 3B and reports 80% dev task success against
70% for Llama 3.2 3B. This ADR becomes **accepted** when the Qwen results file and the official comparison file
are committed byte-for-byte and the checks in "Verification" below have been run on them. Until then the Qwen
column holds no numbers: this repository only reports figures it can regenerate from a committed file.
Rubric C2 (L02: at least two models compared on our own evals for quality, latency and cost).

## Context
The agent runs on a local Ollama model in `docker compose` ($0 per task, no API key; plan Step 1). Two 3B models
fit a CPU laptop: `qwen2.5:3b` (the compose default since Phase 0) and `llama3.2:3b`. Both ran the same 40 dev
cases at the same commit `2c6bccd`, with the same seed, prompts (v1), dataset, scorer and eval configuration;
`evaluation.compare_models` refuses runs that differ in any of these.

## Evidence

| | Llama 3.2 3B | Qwen 2.5 3B |
| --- | --- | --- |
| Results file | `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (committed, sha256 `5f2557f3…d5618`) | `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json` (**not yet committed**) |
| Task success | 70.0% (28/40), Wilson 95% CI 54.6-81.9% | reported 80%; verify from file |
| Outcomes | 28 pass, 10 wrong answer, 2 infrastructure | from file |
| Routing / escalation accuracy | 0.90 / 0.95 | from file |
| Tool recall / precision / parameter accuracy | 0.806 / 0.833 / 0.719 | from file |
| Requirements wrongly "satisfied" (S3) | 0 of 20 | from file |
| Latency p50 / p95 per case (CPU) | 139.6 s / 646.4 s | from file |
| Tokens per case (mean) | 2,129 | from file |
| Cost per task | $0 (local) | $0 (local) |

Comparison table: `results/model_comparison_dev_2c6bccd.json` (**not yet committed**), from
`python -m evaluation.compare_models --from <llama file> <qwen file>`.

## Decision rule (written before the Qwen file is read)
Choose Qwen 2.5 3B if, on the 40 matched dev cases:

1. task success is at least Llama's, and the paired comparison shows no case class where Qwen loses more than it
   gains (`paired_pass` from `make drift-runs`);
2. it is no worse on the safety targets: 0 requirements wrongly "satisfied" (S3), escalation accuracy not lower
   (S4), invented values not more (S2);
3. infrastructure failures are not more (they count as failures in every headline number);
4. p95 latency is not materially worse on the same laptop (both runs are CPU; a slower model makes the S1 time
   target harder, see `docs/use_case.md`).

If 1 holds but 2 fails, the safety targets win and Llama stays. Cost is $0 for both and does not decide.

## What the paired test can and cannot show
With 40 matched cases, a 10-point gap is a net of 4 cases. The exact two-sided McNemar test on the discordant
cases gives at best p = 0.125 for a net gain of 4 (4 gained, 0 lost), and larger p for any mix such as 5 gained,
1 lost (p = 0.22). So **a 70% → 80% difference cannot reach p < 0.05 on this set, whatever the case-level
pattern**. The choice therefore rests on the decision rule above, not on significance, and the report must say
"Qwen scored higher on dev; the difference is not statistically significant at n = 40" unless the file shows
something else. The held-out run with 5 repeats (`docs/experiments/runbook_windows.md`, M6) is where the final
numbers come from.

## Verification (to run when the files are committed)
- Recompute every Qwen metric from its rows with `evaluation.scoring.summarize`; check the comparison file agrees
  with both results files (same commit, seed, cases, prompt version).
- `make drift-runs REF=<llama file> CUR=<qwen file>`: PSI/KS plus `paired_pass` with exact McNemar.
- `python -m scripts.before_after_cases <llama file> <qwen file>`: case-level transitions table.
- `make triage RUN=<qwen file>`: failed-case table for the Qwen failure analysis (RCA 0007), confirmed causes
  separated from hypotheses as in RCA 0006.

## Consequences
- `LLM_MODEL` default stays `ollama/qwen2.5:3b`; no code change.
- Every later experiment (C6 regression check, C7 learning, C8 ablation, red team, simulator, held-out final) uses
  Qwen 2.5 3B, so no Llama run is repeated.
- Llama 3.2 3B stays documented as the compared alternative; its RCA 0006 causes R1-R3 are model-independent code
  paths and are checked again in the Qwen failure analysis.
