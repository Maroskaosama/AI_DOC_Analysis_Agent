# C9: evals in CI block regressions (demo PR #25)

The rubric line for C9 includes "evals in CI block regressions". This file records the evidence. The PR is a demonstration and is **never merged**.

## The deliberate regression

| | |
| --- | --- |
| PR | [#25 "DEMO: CI blocks a deliberate regression (do not merge)"](https://github.com/Maroskaosama/AI_DOC_Analysis_Agent/pull/25), opened Dec 22, base `main` |
| Branch | `demo/ci-blocks-regression` at `2acffb7` = `final-freeze` (`c504cc2`) plus `scripts/demo/ci_regression.patch` |
| Change | one file, `mcp_server/business.py`: switches off the quantity and unit-price checks |
| Frozen runtime | untouched: the change lives only on the demo branch |

## CI result on the PR head `2acffb7` (GitHub check runs, read through the API on Dec 22)

| check | result |
| --- | --- |
| `eval-gate` | **failure**: `GATE FAILED: task_success: 0.700 < baseline 0.800 - 0.05` ([job log](https://github.com/Maroskaosama/AI_DOC_Analysis_Agent/actions/runs/51149213151/job/157964958181)) |
| `tests` | **failure** (the unit tests of the switched-off checks) |
| `secrets`, `compose`, `redteam`, `submission`, `clean-machine` | success |

The gate failure matches the local expectation in `scripts/demo/README.md`: 28/40 = 70.0%, against the floor of 0.80 − 0.05 = 0.75. The same gate passes on `main` (`ee97178`: all 7 checks green).

## Merge blocking

The rubric asks that CI *blocks* the regression. A red check blocks the merge button only when branch protection (or a ruleset) on `main` lists it as a required status check.

| state | evidence |
| --- | --- |
| Before protection (Dec 22, 21:50 UTC) | `GET /repos/.../branches/main` → `protected: false`; `GET .../rulesets` → `[]`; PR #25 `mergeable_state: unstable`, which means the merge was possible despite the red checks |
| Re-check (Dec 24, 17:50 UTC) | still `protected: false`, no rulesets (`GET .../rules/branches/main` → `[]`); PR #25 `mergeable_state: unstable`; checks on `2acffb7` unchanged (`eval-gate` and `tests` failure, the other five success). Branch protection and rulesets cannot be written from the automation session (HTTP 403), so the rule is set by the repository owner |
| After protection | _to be filled in once the rule is enabled: `protected: true`, the required contexts, and PR #25 `mergeable_state: blocked`_ |

Required status checks for `main`: `tests`, `eval-gate`, `secrets`, `compose`, `redteam`, `submission`, `clean-machine`, with "Do not allow bypassing the above settings" turned on so the rule also applies to administrators.

Screenshots (in `docs/screenshots/ci_regression/`): the red `eval-gate` on PR #25, and the merge box showing "Merging is blocked" with `eval-gate` as a required failing check.

## Closing

After the screenshots, PR #25 is closed without merging. The branch is kept until the presentation and deleted afterwards.
