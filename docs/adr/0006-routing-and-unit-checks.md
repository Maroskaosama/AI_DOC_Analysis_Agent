# ADR 0006: two code checks for questions and comparisons sent the wrong way

Status: **proposed** (Dec 25 2026). The condition set for accepting it is met: the real-model check in RCA 0011 passed on
all six cases. The team accepts it when it merges.

## Context
The held-out run passed 18 of 20 cases. Both failures (HO_004, HO_020) started with a wrong workflow. A first
real-model check of a routing rule on Dec 25 fixed the workflow in 6 of 6 cases and all 3 comparisons, but the 3
"how many days" questions still failed: Qwen answered "60", "45" and "21" from the right page, without the unit.

## Decision
Add two deterministic checks, in the style of ADR 0005 option A (the model reads, code checks):
1. `planning.check_route`: change the workflow only when the request and the documents contradict it.
2. `verify.complete_unit`: add a time unit to a bare number, only when the question asks about time and the cited text
   prints that number with exactly one time unit. The number is never changed.

No prompt, model, retrieval or scoring change, and no extra model call.

## Alternatives
- Classify again when the plan is rejected: refused. Plans are also rejected on requirement checks that end correctly.
- Accept "60" in the scorer: refused. The test must not become easier after a failure.
- A new prompt version: slower to verify, and it could change cases that pass today.

## Consequences
- The frozen configuration changes (`docs/frozen_config.md`). The reported held-out result stays 18 of 20 at `c504cc2`.
  HO_004 and HO_020 informed these checks, so passing them now is not a held-out result.
- The fake-model development score rises from 0.800 to 0.825. `results/baseline.json` still says 0.800, so any check
  that expects the exact stored baseline must use the baseline's own commit or a new baseline file.
- A full development run with the real model is still needed before any new performance number is reported.
