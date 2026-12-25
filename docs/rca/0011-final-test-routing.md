# RCA 0011: two final-test requests took the wrong workflow

| | |
| --- | --- |
| Seen in | Held-out run, `results/learning_heldout_ollama-qwen2.5-3b_v1_c504cc2.json` and `..._v3_c504cc2.json`, cases HO_004 and HO_020, all 5 runs of both prompts |
| Severity | wrong result; HO_004 also missed a needed escalation |
| Status | fix proposed and tested offline; **not verified with the real model** |

## Symptom
"Check this invoice against its purchase order." (HO_004, expected compare) and "Within how many days must invoices be
paid under the contract?" (HO_020, expected qa) were both classified as `verify`, so the right tools never ran.

## Evidence
The rows record `workflow: verify`, `routing_ok: false` and tool recall 0. The classifier's raw answer is not stored.

## Root cause
The classifier sees only the request text. A wrong choice is final: nothing checks it after the documents are read.
Why the model prefers `verify` here is not established; the word "check" and the word "contract" are the likely triggers.

A rejected plan is **not** a usable signal: in stored runs the model's plan also breaks the `verify` rules on contract
checks that end correctly (for example HO_013 to HO_016), so "classify again when the plan is rejected" would disturb
good runs.

## Fix
`planning.check_route`, called after classify and again once the documents are read. It changes the workflow only if the
request lists no requirement (no colon) and either
- it is an open question (what, when, how many ...) sent to `verify`: use `qa`; or
- it compares ("against", "match", ...) and the document headings show an invoice with an order or receipt: use `compare`.

Every change is recorded in the task errors and as a trace attribute. No prompt changes and no extra model call.

## Verification
- `tests/test_route_check.py`: no change on any correctly routed development case, and the same mistake repaired end to end.
- Replay of the rule over the 320 stored Qwen rows (dev and held-out): 20 wrong routes corrected, 300 right ones unchanged.
- `tests/test_rca_0006.py`: the low-confidence fallback to qa on an invoice and an order is now corrected to compare.
- Full test suite, CI eval gate and red-team gate on the fake model.

## Real-model check (not run yet)
```
docker compose exec -T app python -m evaluation.run_eval --split heldout --cases HO_004,HO_020 --model ollama/qwen2.5:3b --seed 42 --prompt-version v3 --out /tmp/results --run-id route_ho
docker compose exec -T app python -m evaluation.run_eval --split dev --cases-file evaluation/examples/route_check_cases.jsonl --model ollama/qwen2.5:3b --seed 42 --prompt-version v3 --out /tmp/results --run-id route_new
```
The second command uses four new wordings on development documents.

## Open
- The run with the real model. HO_004 and HO_020 informed this fix, so they are **no longer unseen** and a new score on
  them is not a held-out result. Use new cases (`python -m evaluation.new_case`).
- The configuration is frozen (`docs/frozen_config.md`): merging needs a new ADR and a new development run first.
- Wording outside the rule (for example "reconcile these two files") is still left to the model.
