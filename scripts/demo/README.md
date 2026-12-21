# Demo patches (never merged)

`ci_regression.patch`: a deliberate regression for the "CI blocks a bad PR" demonstration (C9). It switches off the
quantity and unit-price checks in `mcp_server/business.py`; the `eval-gate` job then fails (fake model 28/40 vs the
baseline 32/40, more than 5 points). Steps: `docs/experiments/readiness_dec20.md`, section 4. Apply it only on a
throwaway `demo/...` branch, close the PR unmerged.
