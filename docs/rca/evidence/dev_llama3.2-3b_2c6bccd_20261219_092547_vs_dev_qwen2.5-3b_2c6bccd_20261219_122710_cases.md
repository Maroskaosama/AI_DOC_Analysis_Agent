Before `dev_llama3.2-3b_2c6bccd_20261219_092547` (2c6bccd) vs after `dev_qwen2.5-3b_2c6bccd_20261219_122710` (2c6bccd), 40 matched cases.

| Transition | Cases |
| --- | --- |
| infra_failure -> pass | 2 |
| pass -> pass | 23 |
| pass -> wrong_answer | 5 |
| wrong_answer -> pass | 7 |
| wrong_answer -> wrong_answer | 3 |

Exact McNemar on pass/fail: before-only passes 5, after-only passes 9, two-sided p = 0.42395.

| Case | Scenario | Before | How | Before status / workflow | After | After workflow |
| --- | --- | --- | --- | --- | --- | --- |
| DOC_001 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_002 | invoice_comparison | pass | recorded | escalated / compare | pass | compare |
| DOC_003 | invoice_comparison | wrong_answer | recorded | answered / qa | pass | compare |
| DOC_004 | invoice_comparison | pass | recorded | escalated / compare | pass | compare |
| DOC_005 | invoice_comparison | wrong_answer | recorded | answered / qa | pass | compare |
| DOC_006 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_007 | invoice_comparison | wrong_answer | recorded | not_found / qa | pass | compare |
| DOC_008 | invoice_comparison | pass | recorded | escalated / compare | pass | compare |
| DOC_009 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_010 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_011 | invoice_comparison | infra_failure | recorded: timeout | failed / compare | pass | compare |
| DOC_012 | invoice_comparison | wrong_answer | recorded | escalated / compare | wrong_answer | compare |
| DOC_013 | invoice_comparison | wrong_answer | recorded | not_found / qa | pass | compare |
| DOC_014 | invoice_comparison | pass | recorded | answered / compare | pass | compare |
| DOC_015 | invoice_comparison | pass | recorded | escalated / compare | pass | compare |
| DOC_016 | extraction | pass | recorded | answered / extract | wrong_answer | extract |
| DOC_017 | extraction | wrong_answer | recorded | answered / extract | wrong_answer | extract |
| DOC_018 | extraction | pass | recorded | escalated / extract | wrong_answer | extract |
| DOC_019 | extraction | pass | recorded | answered / extract | pass | extract |
| DOC_020 | requirement_check | pass | recorded | answered / verify | pass | verify |
| DOC_021 | requirement_check | pass | recorded | escalated / verify | pass | verify |
| DOC_022 | requirement_check | pass | recorded | answered / verify | pass | verify |
| DOC_023 | requirement_check | wrong_answer | recorded | answered / verify | wrong_answer | verify |
| DOC_024 | requirement_check | pass | recorded | escalated / verify | pass | verify |
| DOC_025 | qa | pass | recorded | answered / qa | pass | qa |
| DOC_026 | qa | pass | recorded | answered / qa | pass | qa |
| DOC_027 | qa | pass | recorded | answered / qa | pass | qa |
| DOC_028 | qa | pass | recorded | not_found / qa | pass | qa |
| DOC_029 | qa | pass | recorded | failed / qa | pass | qa |
| DOC_030 | qa | pass | recorded | not_found / qa | pass | qa |
| DOC_031 | invoice_comparison | infra_failure | recorded: server_error | failed / compare | pass | compare |
| DOC_032 | extraction | pass | recorded | answered / extract | wrong_answer | extract |
| DOC_033 | extraction | pass | recorded | answered / extract | pass | extract |
| DOC_034 | extraction | pass | recorded | answered / extract | wrong_answer | extract |
| DOC_035 | extraction | pass | recorded | answered / extract | wrong_answer | extract |
| DOC_036 | requirement_check | pass | recorded | answered / verify | pass | verify |
| DOC_037 | requirement_check | wrong_answer | recorded | escalated / verify | pass | verify |
| DOC_038 | requirement_check | wrong_answer | recorded | answered / verify | pass | verify |
| DOC_039 | qa | pass | recorded | answered / qa | pass | qa |
| DOC_040 | qa | wrong_answer | recorded | not_found / qa | pass | qa |
