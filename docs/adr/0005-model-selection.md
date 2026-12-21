# ADR 0005: Qwen 2.5 3B as the production model

Status: **accepted** (Dec 19 2026). The team chose option A (keep Qwen, add the two missing code checks first);
the M3 dev run met both conditions: 0 requirements wrongly "satisfied" and no extraction loss (8 of 8, Llama 7 of
8). See "M3 gate".

## Context
The agent runs on a local Ollama model in `docker compose` ($0 per task, no API key; plan Step 1). Two 3B models
fit a CPU laptop: `qwen2.5:3b` (the compose default since Phase 0) and `llama3.2:3b`. Both ran the same 40 dev
cases at the same commit `2c6bccd`, with the same seed, prompts (v1), dataset, scorer and eval configuration;
`evaluation.compare_models` refuses runs that differ in any of these.

## Evidence

| | Llama 3.2 3B | Qwen 2.5 3B |
| --- | --- | --- |
| Results file | `results/dev_llama3.2-3b_2c6bccd_20261219_092547.json` (sha256 `5f2557f3…d5618`) | `results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json` (sha256 `34535695…b3bc27a`) |
| Task success | 70.0% (28/40), Wilson 95% CI 54.6-81.9% | **80.0% (32/40)**, Wilson 95% CI 65.2-89.5% |
| Outcomes | 28 pass, 10 wrong answer, 2 infrastructure | 32 pass, 8 wrong answer, 0 infrastructure |
| Routing / escalation accuracy | 0.90 / 0.95 | **1.00 / 1.00** |
| Tool recall / precision / parameter accuracy | 0.806 / 0.833 / 0.719 | **0.933 / 0.978 / 0.937** |
| Comparison (S1): findings found, false alarms | 12 of 23, 0 | **22 of 23**, 0 |
| Extraction (S2): cases passed, invented values | **7 of 8**, 1 (currency) | 2 of 8, **0** |
| Requirements (S3): wrongly "satisfied" | **0 of 20** (3 satisfied returned "unclear") | **1 of 20, critical** (DOC_023) |
| Escalations (S4) | 9 of 10, 1 unneeded | **10 of 10**, 0 unneeded |
| Latency p50 / p95 per case (CPU) | **139.6 s** / 646.4 s | 194.1 s / **603.5 s** |
| Tokens per case (mean) | **2,129** | 2,703 |
| Wall time, 40 cases | 2 h 53 min | 2 h 58 min |
| Cost per task | $0 (local) | $0 (local) |

Per scenario, task success Llama → Qwen: comparison 56% → 94%, extraction 88% → 25%, requirement check 62% →
88%, Q&A 88% → 100%. Same commit, seed, prompt v1, 40 cases, `LLM_MAX_TOKENS` 1024, `LLM_NUM_CTX` 8192, timeout
300 s, 1 retry in both files. Every figure recomputed from the rows (`evaluation.scoring.summarize`) and matches
both files and the comparison file.

Comparison table: `results/model_comparison_dev_2c6bccd.json` (committed, sha256 `5d1d650a…b018a89d3`), from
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

## Paired comparison (done)
`python -m evaluation.drift_runs <llama> <qwen>`: on 40 matched cases, 23 pass with both, 3 fail with both,
**9 pass only with Qwen, 5 pass only with Llama: exact McNemar p = 0.424**. Qwen's 4-case net gain is not
statistically significant at n = 40, as stated above before the file was read. Gains: the 4 routing misses
(DOC_003/005/007/013), 2 requirement checks (DOC_037/038), the lost answer (DOC_040) and the 2 Llama
infrastructure failures (DOC_011/031). Losses: 5 extractions (DOC_016/018/032/034/035). Drift: outcome PSI 0.335,
tokens KS p = 0.002 (Qwen uses more), latency KS p = 0.08. Evidence:
`results/drift_runs_dev_llama3.2-3b_2c6bccd_20261219_092547_vs_dev_qwen2.5-3b_2c6bccd_20261219_122710.json`,
`docs/rca/evidence/dev_llama3.2-3b_2c6bccd_20261219_092547_vs_dev_qwen2.5-3b_2c6bccd_20261219_122710_cases.md`;
failure analysis: [RCA 0007](../rca/0007-qwen-dev-failures-2c6bccd.md).

## Result against the decision rule

| Criterion | Result | Met? |
| --- | --- | --- |
| 1a. Task success at least Llama's | 80% vs 70% | yes |
| 1b. No case class where Qwen loses more than it gains | extraction: 0 gained, 5 lost | **no** |
| 2. S3: 0 requirements wrongly "satisfied" | 1 (critical, DOC_023) vs 0 | **no** |
| 2. S4: escalation accuracy not lower | 1.00 vs 0.95 | yes |
| 2. S2: invented values not more | 0 vs 1 | yes |
| 3. Infrastructure failures not more | 0 vs 2 | yes |
| 4. p95 latency not materially worse | 603.5 s vs 646.4 s (p50 194 s vs 140 s) | yes |

By the rule as written, Llama stays. Both Qwen failures trace to checks missing in code, not to anything only Qwen
can do (RCA 0007): the identifiers are printed in the documents and can be grounded like amounts (Q1, also behind
Llama's invented currency), and a "satisfied" verdict whose numbers contradict the cited clause can be caught in
code (Q2). Llama's own failures (routing fallback, unclear verdicts) are the ones Qwen does not have.

Options for the team:
- **A. Keep Qwen, fix the two missing checks first** (identifier grounding; numeric consistency for "satisfied"),
  chosen and verified on dev in M3; accept the ADR only if M3 shows 0 wrongly satisfied and no extraction loss.
  **Chosen by the team on Dec 19.**
- **B. Follow the rule: switch to Llama 3.2 3B** for the remaining experiments.
- **C. Keep Qwen as is** and report the S3 failure as a known limitation.

## M3 gate (done Dec 19)
Qwen 2.5 3B, all 40 dev cases, commit `2daba53` (the two checks and the ADR 0004 retrieval change), Colab T4
(`results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`; every figure recomputed from its rows):

| | Qwen at `2c6bccd` (laptop CPU) | **Qwen at `2daba53` (Colab T4)** | Gate |
| --- | --- | --- | --- |
| Task success | 80.0% (32/40) | **92.5% (37/40)** | — |
| Requirements wrongly "satisfied" (S3) | 1 of 20 (critical) | **0 of 20** | met |
| Extraction cases passed (S2) | 2 of 8 | **8 of 8** (Llama 7 of 8) | met |
| Escalation accuracy | 1.00 | 0.95 (DOC_009, DOC_023 escalated unneeded) | — |
| Routing / tool recall / precision / parameter accuracy | 1.00 / 0.933 / 0.978 / 0.937 | 1.00 / 0.925 / 0.971 / 0.929 | — |
| Infrastructure failures | 0 | 0 | — |

Case level: 6 fail → pass (every extraction), 1 pass → fail (DOC_009), exact McNemar p = 0.125. DOC_023 now
comes back "unclear" and escalated (safe; still scored as a failure). DOC_009 lost the supplier in one extraction
(RCA 0008; a model-side omission the option A code does not touch). Escalation accuracy is back to Llama's 0.95,
so rule 2 ("not lower than Llama") still holds. Latency is not compared: the two runs ran on different hardware and
Ollama versions as well as different code.

## Option A: what changed in code (Dec 19, PR #23)
- `mcp_server/tools.py` `_ground_text_fields` + `document_processing/structured.py` `labelled_text_fields`:
  `invoice_number`, `po_number`, `receipt_number` and `currency` are grounded like amounts. A value printed as
  "Label: value" or on the title line wins and fills a missing one; a model value printed nowhere is left out and
  reported as missing (this also fixes Llama's invented currency, RCA 0006 R3). Identifiers must look like one
  (one token with a digit), so a heading such as "Invoice for services" is never read as a number.
- `mcp_server/business.py` `requirement_number_clash` + `tools._confirm_numbers`: a "satisfied" verdict whose
  requirement states a number with a unit (days, weeks, months, years, %) that the cited text contradicts becomes
  "unclear" with both numbers in the reason; a critical unclear requirement escalates. It never sets "not
  satisfied". Always on (a correctness check, not a security guard, so `GUARDS=off` keeps it).
- Dev-only false-positive tests (`tests/test_grounding_checks.py`): no dev requirement expected satisfied
  clashes (12 with numbers), the contradicted ones do (DOC_022, DOC_023); identifiers read from every dev
  extraction document equal the ground truth. Fake-model dev eval unchanged (32/40, no case changes). RCA tests
  updated to assert the fixed behaviour.
- Limits: the numeric check reads a chunk, not a clause, so a contradicting clause can be missed when the same
  number appears elsewhere in the cited text (a missed catch, never a false alarm on these documents). Checked on
  dev documents from one generator.

## Verification (done Dec 19)
- Recompute every Qwen metric from its rows with `evaluation.scoring.summarize`; check the comparison file agrees
  with both results files (same commit, seed, cases, prompt version).
- `make drift-runs REF=<llama file> CUR=<qwen file>`: PSI/KS plus `paired_pass` with exact McNemar (above).
- `python -m scripts.before_after_cases <llama file> <qwen file>`: case-level transitions table (above).
- `make triage RUN=<qwen file>` and RCA 0007, with 6 reproduction tests (`tests/test_rca_0007.py`).

## Consequences (if Qwen is kept, options A or C)
- `LLM_MODEL` default stays `ollama/qwen2.5:3b`; no code change for the model itself.
- Every later experiment (C6 regression check, C7 learning, C8 ablation, red team, simulator, held-out final) uses
  Qwen 2.5 3B, so no Llama run is repeated.
- Llama 3.2 3B stays documented as the compared alternative; its RCA 0006 causes R1-R3 are model-independent code
  paths and are checked again in the Qwen failure analysis.
