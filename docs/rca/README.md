# Root cause analyses (C11)

Phase 4. Each analysis starts from a real failure seen on this project (a real-model run, a smoke test or an
audit), not from a constructed example, and follows the same structure: symptom, evidence, timeline, five whys,
root cause (or the ranked hypotheses when it is not established), fix, verification and what is still open.
Lecture terms: failure taxonomy (infrastructure vs model vs agent error), observability-driven debugging (the
trace and the per-case outcome), regression test per root cause, and "do not confirm a hypothesis you have not
tested".

| # | Failure | Where it was seen | Root cause | Status |
| --- | --- | --- | --- | --- |
| [0001](0001-overnight-llama-baseline.md) | Overnight Llama 3.2 3B dev run: 17.5% pass, timeouts and refused connections | Overnight 40-case run, team laptop (CPU) | **Not established.** Contributing design causes fixed (unbounded calls, no readiness check, no checkpoint, failures not classified). Memory pressure is the leading hypothesis, untested | Mitigated (PR #19). Overnight file: 29 of 33 failures infrastructure (26 timeouts, 2 resets, 1 runner crash; no refused connection). H1 strengthened, untested |
| [0002](0002-ungrounded-extracted-amounts.md) | False arithmetic errors on a matching invoice (DOC_001) | qwen2.5:1.5b smoke test, PR #19 code | Amounts the small model extracted were trusted without checking them against the printed text | Fixed (PR #20), regression tests, DOC_001 passed in the Llama 3.2 3B smoke test |
| [0003](0003-repetition-loop-misclassified.md) | Extraction aborted: "token repeat limit reached" (DOC_016), counted as an infrastructure failure | qwen2.5:1.5b smoke test | A model repetition loop was classified like a server outage, and nothing recovered from it | Fixed (PR #20), regression tests, DOC_016 passed in the Llama 3.2 3B smoke test |
| [0004](0004-incomplete-requirement-coverage.md) | Only 1 of 3 requested requirements checked (DOC_020) | qwen2.5:1.5b smoke test | The model's plan was validated for allowed tools and arguments, not for completeness | Fixed (PR #20), requirement coverage metric, DOC_020 passed in the Llama 3.2 3B smoke test |
| [0005](0005-tool-timeouts-reported-as-internal-errors.md) | Tool timeouts shown as `internal_error` on dashboards and in failure reports | Phase 3 audit, live `otel-lgtm` stack | The MCP client's task group wraps the deadline in an `ExceptionGroup`, so the timeout branch never matched | Fixed (Phase 3 branch), regression test |
| [0006](0006-llama-dev-failures-2c6bccd.md) | 12 failed cases (10 wrong answers, 2 infrastructure failures) of the full Llama 3.2 3B dev run, 70% pass | Full 40-case run at `2c6bccd`, team laptop (CPU), Dec 19 | **Confirmed:** compare plans not completed with `calculate_totals` (DOC_012), non-amount fields not grounded (DOC_017), qa fallback ignores uploaded document kinds (4 routing misses; trigger not established). **Hypotheses:** 3 satisfied requirements returned unclear and 1 lost answer (retrieval ruled out; raw model output not kept); 2 infrastructure failures (see 0001) | Analysed, 10 reproduction tests; R3 fixed with RCA 0007 fix 1 |
| [0007](0007-qwen-dev-failures-2c6bccd.md) | 8 failed cases (all wrong answers) of the full Qwen 2.5 3B dev run, 80% pass; one critical requirement wrongly "satisfied" | Full 40-case run at `2c6bccd`, team laptop (CPU), Dec 19 | **Confirmed:** the model's extraction left out both identifiers and no code checked text fields (6 cases); a "satisfied" verdict contradicting the cited numbers had no code check (DOC_023); compare plans lack `calculate_totals` (DOC_012, as with Llama). **Hypothesis:** why Qwen left out the identifiers | Fixed: identifier grounding and the numeric check (ADR 0005 option A); M3 confirmed extraction 8/8 and 0 wrongly satisfied |
| [0008](0008-m3-dev-gate-2daba53.md) | 3 failed cases of the M3 dev gate run (Qwen 2.5 3B, 92.5%); escalation accuracy 100% → 95% | Full 40-case run at `2daba53`, Colab T4, Dec 19 | **Confirmed by elimination:** DOC_009 lost the supplier in one extraction (currency and total are grounded, supplier is not); DOC_023 now safe ("unclear", escalated); DOC_012 is RCA 0006 R2. **Hypothesis:** run-to-run variation on the new runtime | Analysed, 2 reproduction tests; dev diagnostics D1-D2 in `docs/experiments/runbook_colab.md` |

The smoke tests are 4-case development checks, not benchmarks (`evaluation/README.md`). The RCAs use them as
evidence of a failure mode, never as a performance number.

**How a new RCA gets written:** triage the failed cases of a run (`make triage RUN=results/<run>.json`), export the failing trace or session
(`make export-failures`, `make export-feedback`), compare runs (`make drift-runs REF=... CUR=...`), write `000N-<slug>.md` from
[`TEMPLATE.md`](TEMPLATE.md), add a regression test named after the root cause, and link the commit.
