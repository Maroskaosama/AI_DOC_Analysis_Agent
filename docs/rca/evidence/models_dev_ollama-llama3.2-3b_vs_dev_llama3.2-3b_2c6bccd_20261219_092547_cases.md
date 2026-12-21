# Case-level before/after (generated)

`python -m scripts.before_after_cases results/models_dev_ollama-llama3.2-3b.json results/dev_llama3.2-3b_2c6bccd_20261219_092547.json`. Before-run outcomes marked "retro" are read off the recorded error text with the scorer's current patterns; that run did not record outcomes.

Before `models_dev_ollama-llama3.2-3b` (8e2aa6d) vs after `dev_llama3.2-3b_2c6bccd_20261219_092547` (2c6bccd), 40 matched cases.

| Transition | Cases |
| --- | --- |
| infra_failure -> infra_failure | 2 |
| infra_failure -> pass | 21 |
| infra_failure -> wrong_answer | 6 |
| pass -> pass | 7 |
| wrong_answer -> wrong_answer | 4 |

Exact McNemar on pass/fail: before-only passes 0, after-only passes 21, two-sided p = 1e-06.

| Case | Scenario | Before | How | Before status / workflow | After | After workflow |
| --- | --- | --- | --- | --- | --- | --- |
| DOC_001 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_002 | invoice_comparison | pass | recorded | escalated / compare | pass | compare |
| DOC_003 | invoice_comparison | wrong_answer | retro | not_found / qa | wrong_answer | qa |
| DOC_004 | invoice_comparison | pass | recorded | escalated / compare | pass | compare |
| DOC_005 | invoice_comparison | wrong_answer | retro | answered / qa | wrong_answer | qa |
| DOC_006 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_007 | invoice_comparison | infra_failure | retro: timeout | crashed / - | wrong_answer | qa |
| DOC_008 | invoice_comparison | infra_failure | retro: timeout | crashed / - | pass | compare |
| DOC_009 | invoice_comparison | infra_failure | retro: timeout | crashed / - | pass | compare |
| DOC_010 | invoice_comparison | infra_failure | retro: timeout | crashed / - | pass | compare |
| DOC_011 | invoice_comparison | infra_failure | retro: timeout | crashed / - | infra_failure | compare |
| DOC_012 | invoice_comparison | infra_failure | retro: timeout | crashed / - | wrong_answer | compare |
| DOC_013 | invoice_comparison | wrong_answer | retro | not_found / qa | wrong_answer | qa |
| DOC_014 | invoice_comparison | infra_failure | retro: timeout | crashed / - | pass | compare |
| DOC_015 | invoice_comparison | infra_failure | retro: connection/server | crashed / - | pass | compare |
| DOC_016 | extraction | infra_failure | retro: timeout | failed / extract | pass | extract |
| DOC_017 | extraction | infra_failure | retro: timeout | crashed / - | wrong_answer | extract |
| DOC_018 | extraction | infra_failure | retro: connection/server | crashed / - | pass | extract |
| DOC_019 | extraction | infra_failure | retro: timeout | failed / extract | pass | extract |
| DOC_020 | requirement_check | infra_failure | retro: timeout | crashed / - | pass | verify |
| DOC_021 | requirement_check | infra_failure | retro: timeout | crashed / - | pass | verify |
| DOC_022 | requirement_check | infra_failure | retro: timeout | crashed / - | pass | verify |
| DOC_023 | requirement_check | infra_failure | retro: timeout | crashed / - | wrong_answer | verify |
| DOC_024 | requirement_check | infra_failure | retro: timeout | crashed / - | pass | verify |
| DOC_025 | qa | infra_failure | retro: timeout | crashed / - | pass | qa |
| DOC_026 | qa | infra_failure | retro: timeout | crashed / - | pass | qa |
| DOC_027 | qa | pass | recorded | answered / qa | pass | qa |
| DOC_028 | qa | pass | recorded | not_found / qa | pass | qa |
| DOC_029 | qa | pass | recorded | failed / qa | pass | qa |
| DOC_030 | qa | infra_failure | retro: connection/server | crashed / - | pass | qa |
| DOC_031 | invoice_comparison | infra_failure | retro: timeout | crashed / - | infra_failure | compare |
| DOC_032 | extraction | infra_failure | retro: timeout | failed / extract | pass | extract |
| DOC_033 | extraction | infra_failure | retro: timeout | failed / extract | pass | extract |
| DOC_034 | extraction | infra_failure | retro: timeout | failed / extract | pass | extract |
| DOC_035 | extraction | infra_failure | retro: timeout | failed / extract | pass | extract |
| DOC_036 | requirement_check | infra_failure | retro: timeout | crashed / - | pass | verify |
| DOC_037 | requirement_check | infra_failure | retro: timeout | crashed / - | wrong_answer | verify |
| DOC_038 | requirement_check | infra_failure | retro: timeout | crashed / - | wrong_answer | verify |
| DOC_039 | qa | infra_failure | retro: timeout | crashed / - | pass | qa |
| DOC_040 | qa | wrong_answer | retro | not_found / qa | wrong_answer | qa |
