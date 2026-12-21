# Eval candidates from failing traces (C10)

Written by `make export-failures` / `python -m scripts.export_failures` from failing Tempo traces and failed
simulator sessions. Each file is one distinct failure in the eval case format, with `"split": "candidate"`,
`"needs_review": true` and an `observed` block (trace id, status, fault, errors; redacted).

**Not part of any eval run.** `evaluation/run_eval.py` reads only `dev/` and `heldout/`. To promote a candidate:

1. Open its trace in Grafana (Explore > Tempo > trace id) and check what really happened.
2. Check or fill in `conversation`, `state.documents`, `expected_tool_calls`, `expected_result`,
   `expected_escalation`. Candidates copied from a dev case keep that case's expectations: confirm they still
   hold under the observed fault.
3. Give it a new `DOC_###` id, set `"split": "dev"`, drop `needs_review` / `observed` / `review_notes`, append it
   to `evaluation/dataset/dev/cases.jsonl` (documents under `dev/docs/`), and rerun `make eval`.

Never promote into `heldout/`. Candidates from fake-model runs are pipeline checks; commit candidates from real
traffic only.
