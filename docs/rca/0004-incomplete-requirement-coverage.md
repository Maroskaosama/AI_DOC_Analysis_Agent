# RCA 0004: Only 1 of 3 requested requirements was checked (DOC_020)

| | |
| --- | --- |
| Seen in | qwen2.5:1.5b development smoke test, PR #19 code, Dec 19 2026 |
| Severity | Wrong result: two requirements silently missing |
| Status | Fixed (PR #20) and verified |

## Symptom
The user listed three contract requirements; the result covered one, and the other two never appeared.

## Evidence
Smoke-test DOC_020 row: the plan's `check_requirements` step carried one requirement.

## Five whys
1. Why one requirement? The model's plan passed only one to `check_requirements`.
2. Why was the plan accepted? `agent/planning.py` validated plans for allowed tools, argument types and file
   names, not for completeness against the request.
3. Why did the user not notice? The report listed what was checked; nothing said what was left out.
4. Why did the eval not catch it as its own failure? Task success failed, but no metric said "coverage".
5. Why does the model drop items? Small models summarise long lists; the planner trusted the model with a
   bookkeeping job code can do exactly.

## Root cause
Plan validation checked that the plan was allowed, not that it covered what the user asked for.

## Fix (PR #20, code only)
`planning.cover_requirements`: when the request lists two or more requirements, the check covers exactly those in
the user's words; missing ones are added, merged or invented ones dropped, and a note is kept in `plan_error`
(shown in "What the agent did"). New metric `requirement_coverage`, next to task success, never instead of it.

## Verification
`tests/test_smoke_regressions.py`: a plan that drops requirements is completed, merged or invented ones replaced,
complete plans left alone, the agent checks every requested requirement even when the plan drops two, coverage
scored separately. Fake dev eval: coverage 1.0. Llama 3.2 3B smoke test: DOC_020 passed, coverage 100%.

## Open
None.
