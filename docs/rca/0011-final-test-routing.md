# RCA 0011: two final-test requests took the wrong workflow

| | |
| --- | --- |
| Seen in | Held-out run, `results/learning_heldout_ollama-qwen2.5-3b_v1_c504cc2.json` and `..._v3_c504cc2.json`, cases HO_004 and HO_020, all 5 runs of both prompts |
| Severity | wrong result; HO_004 also missed a needed escalation |
| Status | **both checks verified with the real model** on the 2 missed cases and 4 new requests (6 of 6); ADR 0006 accepted |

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

**Second part, the missing unit.** Once routed well, HO_020 still failed: the model answered "60" from the right page,
and the expected answer is "60 days". Two new questions failed the same way ("45", "21"). `verify.complete_unit` adds
the unit when the cited text prints exactly one time unit after that number. The scorer was not changed.

## Verification
- First real-model check, Dec 25 (Qwen 2.5 3B, prompt v3, seed 42, laptop CPU, routing check only):
  `docs/rca/evidence/0011_route_ho.json` and `0011_route_new.json`. Workflow right in 6 of 6; HO_004, ROUTE_001 and
  ROUTE_002 pass; HO_020, ROUTE_003 and ROUTE_004 fail on the missing unit.
- Replay of the model's three answers through the unit check: all three pass.
- Second real-model check, Dec 25, commit `28fbd6e`, same model, prompt, seed and machine, both checks on:
  `docs/rca/evidence/0011_route_ho_2.json` and `0011_route_new_2.json`. **6 of 6 pass**, workflow and escalation right in
  6 of 6, 0 hallucinations, 0 infrastructure failures. One run per case.
- `tests/test_route_check.py`: no change on any correctly routed development case, and the same mistake repaired end to end.
- Replay of the rule over the 320 stored Qwen rows (dev and held-out): 20 wrong routes corrected, 300 right ones unchanged.
- `tests/test_rca_0006.py`: the low-confidence fallback to qa on an invoice and an order is now corrected to compare.
- Full test suite, CI eval gate and red-team gate on the fake model.

## Real-model check (commands of the second check)
```
docker compose exec -T app python -m evaluation.run_eval --split heldout --cases HO_004,HO_020 --model ollama/qwen2.5:3b --seed 42 --prompt-version v3 --out /tmp/results --run-id route_ho_2
docker compose exec -T app python -m evaluation.run_eval --split dev --cases-file evaluation/examples/route_check_cases.jsonl --model ollama/qwen2.5:3b --seed 42 --prompt-version v3 --out /tmp/results --run-id route_new_2
```
The second command uses four new wordings on development documents.

## Open
- HO_004 and HO_020 informed this fix, so they are **no longer unseen**. Passing them is not a held-out result and the
  reported result stays 18 of 20. The four new requests use development documents and were written for this fix.
- The configuration is frozen (`docs/frozen_config.md`): ADR 0006 records the change. A full real-model
  development run is still needed before any new performance number.
- Wording outside the rule (for example "reconcile these two files") is still left to the model.
