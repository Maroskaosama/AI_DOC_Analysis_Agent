# Team handoff (Dec 20)

> **Dec 21 update:** M7 r2c and M9 are executed and committed (M7 κ target not met; all four M9 alerts fired);
> the unseen rehearsal is done. What is left, with exact commands: `docs/experiments/final_plan_dec22_24.md`.

Who takes over what: the **teammate** runs M7 (a fresh, independent human labelling attempt named `r2c`) and,
if there is time, helps with M8. **Maro** finishes M9 on the laptop and uploads its files. Nobody merges a PR, and
nobody changes the production configuration. Experiments that are already done are not run again.

- Repository: https://github.com/Maroskaosama/AI_DOC_Analysis_Agent
- Branch: `claude/project-thread-zrt1fx` (PR #23, https://github.com/Maroskaosama/AI_DOC_Analysis_Agent/pull/23)
- Latest evidence commit before this handoff: `93e7b3c`. This file is added in the commit right after it.
- Merge order, only after Maro's approval: #18 → #22 → #23 → #21 (`docs/merge_order.md`).

## 1. Completion status

| Milestone | Rubric | Status | Evidence |
| --- | --- | --- | --- |
| M1-M3 | C2, C6, C11 | done | `docs/experiments/results_consolidated.md` |
| M4 prompt v3 + freeze | C7, C11 | done, frozen Dec 19 | `docs/frozen_config.md` |
| M5 ablation | C8 | done, single agent kept (ADR 0003 accepted) | `results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json` |
| M6 red team | C12 | done (custom suite 0/30 off and on; DeepTeam reviewed, RCA 0009) | `results/security/`, `docs/phase4_security.md` |
| M7 LLM judge vs humans | C9 | **not satisfied.** Judge runs done. No valid human label set yet: round 1 sheets all pass (κ 0.00, degenerate); round 2 attempt 1 rejected (all pass on 20 known-wrong answers). Next: attempt `r2c` | `docs/experiments/m7_judge_kappa.md` |
| M8 user study, 5 testers | C3 | **not started** (`evaluation/user_study/sessions.csv` and `sus.csv` hold only their header) | kit: `docs/user_study_kit/`, `docs/user_study.md` |
| M9 300 sessions + 4 alerts + screenshots | must-have, C10 | **in progress, not complete.** Phase 1 and phase 2 done, verified and committed (drift detected as designed; injected timeouts ran with an inherited 600 s deadline, outcomes unaffected). Grafana check, the four alerts and the screenshots are pending | section 6, `docs/experiments/m9_simulation.md` |
| M10 held-out, v1 vs v3, 5 runs | C7, C9 | not started; only after the merges | section 5 |
| CI-blocks-regression demo PR | C9 | team opens it after the merges (team decision) | `scripts/demo/ci_regression.patch` |

The previous human-evaluation attempts stay in the repository unchanged, as a record:
`evaluation/judge/labels/ollama-qwen2.5-3b_seed42_A.csv`, `_B.csv` (round 1) and
`evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_A.csv`, `_B.csv` (round 2 attempt 1, rejected). Never
edit, refill or delete them.

## 2. Frozen configuration (do not change)

Qwen 2.5 3B (`ollama/qwen2.5:3b`), prompt **v3**, BM25 with the document title line (no vector index), guards on,
sandboxed parsing, single planner-executor agent, temperature 0, `LLM_MAX_TOKENS=1024`, `LLM_NUM_CTX=8192`, seed
42. Frozen runtime commit `059f78d`: later commits change only docs, scripts, results and tests. The compose default
is this configuration. Full record: `docs/frozen_config.md`.

## 3. Setup on another Windows computer (once)

Needs Git, Python 3.12 (with the `py` launcher) and, for M8 only, Docker Desktop. The teammate needs access to the
repository (Maro adds them as a collaborator on GitHub).

```powershell
git clone https://github.com/Maroskaosama/AI_DOC_Analysis_Agent.git aidoc
cd aidoc
git checkout claude/project-thread-zrt1fx
git pull
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned, then again
pip install -r requirements-dev.txt
python -m pytest -q                   # all pass, about 2-3 min, no model or Docker needed
git log -1 --format=%h                # the handoff commit or later
```

## 4. M7: independent human labelling, attempt `r2c` (teammate) — no GPU, no Ollama, no Docker

The samples (seed 43, 60 answers, 20 of them replaced by known-wrong values) and the judge's verdicts (rubric v2)
already exist and are committed. Nothing is sampled or judged again; only the human labels are new.

**Who labels:** two different people, each alone, by hand. If possible not the people who filled the earlier
sheets. The teammate may be one of them. No AI tool may suggest or fill any label. Labellers do not open the
samples files, the verdicts file, `results/`, or the M7 pages in `docs/experiments/` until both sheets are done.

**The rule** (also printed by the labelling tool):
- `pass` when the answer states the reference value (any date or number format) and the evidence shown supports
  it, or when the reference is `NOT IN DOCUMENT` and the answer is "(no answer)".
- An excerpt is cut at 300 characters. If it is from the right document and stops before the value, count the
  answer as supported unless some excerpt shows a different value.
- `fail` for anything else: wrong value, invented value for an unanswerable question, no answer to an answerable
  one.
- Calibrate first on 5 round 1 items (seed 42 sheet, any 5 rows), only to agree on the rule. Never report them again.

```powershell
# 1. Fresh blank sheets (refuses to replace any existing sheet)
python -m evaluation.llm_judge sheets --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --attempt r2c
#    -> evaluation\judge\labels\ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv and _r2c_B.csv

# 2. Labeller A, then labeller B, each alone. The terminal tool shows one item at a time and saves after every
#    answer (q to stop, run again to continue). Do not fill the column in bulk in a spreadsheet.
python -m evaluation.llm_judge label --sheet evaluation\judge\labels\ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv
python -m evaluation.llm_judge label --sheet evaluation\judge\labels\ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv

# 3. Acceptance check first: a sheet counts only if it fails at least 18 of the 20 known-wrong answers
python -m scripts.m7_kappa_analysis --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv --page-reference --out results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2_r2c.json
#    read "status" and "acceptance_check" in the output file

# 4. Only if both sheets are accepted: the C9 number (judge vs each human; target kappa >= 0.6)
python -m evaluation.llm_judge kappa --verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv
#    -> results\judge_kappa_ollama-qwen2.5-3b_<timestamp>.json
```

**Procedure note** (one per labeller, plain text, `evaluation\judge\labels\ollama-qwen2.5-3b_seed43_mixed_r2c_<A|B>_procedure.txt`):
labeller (name or code), date, start and end time, tool used (terminal or spreadsheet), worked alone (yes/no), saw
the other sheet (yes/no), AI used (yes/no), questions about the rule and the answer given.

Whatever the result, it is reported as it is. If the sheets pass the check and κ < 0.6, C9 is "measured, not met"
(the v2 judge reached κ 0.48 against the deterministic reference, so this is likely). Do not change labels, the
rubric or the threshold after seeing the result.

## 5. M8: user study, 5 testers (teammate, if available) — Docker, no GPU

The printable kit (PDFs, SUS sheet) and the **four files the testers upload** (`1_invoice_INV-2041.pdf`,
`2_purchase_order_PO-0815.pdf`, `4_contract_SA-325.pdf`, `5_delivery_receipt_GRN-5531.xlsx`) are not in Git: Maro
sends the teammate `C3_final_kit.zip` from the project's `handoff/` folder.

Follow `docs/experiments/runbook_windows.md`, section M8, from the `aidoc` folder above instead of `aidoc-pr23`.
In short: quit the native Ollama app, then `docker compose up -d --build`, check that the app reports
`ollama/qwen2.5:3b v3`, warm it up with `scripts.smoke_qa`, run one session per tester with the kit in
`docs/user_study_kit/`, break and fix the search tool around task 5, record tester codes T1-T5 only (no names), and
fill `evaluation\user_study\sessions.csv` and `sus.csv`. After the fifth tester:

```powershell
python -m evaluation.user_study report --model ollama/qwen2.5:3b --prompt-version v3
```

## 6. M9: Maro's laptop (in progress)

Phase 1 and phase 2 are done and verified (`docs/experiments/m9_simulation.md`); do not rerun them. Remaining, in
the `aidoc-pr23` folder (commands in `docs/experiments/runbook_windows.md`, section M9), in a **new PowerShell
window** or after `Remove-Item Env:LLM_TOOL_TIMEOUT_S, Env:TOOL_TIMEOUT_S, Env:FAULT_TIMEOUT_EXTRA_S -ErrorAction SilentlyContinue`,
so the alert runs use the short fake-model timeouts:
1. `git pull` (the simulator now warns about inherited timeouts and records them).
2. `python -m scripts.grafana_check` (every dashboard panel has data).
3. The four alert scenarios, one at a time, each followed by its `--wait-firing` check.
4. Screenshots in `docs\screenshots\m9\`: `overview`, `tools`, `llm`, `security`, `experiments`, `alerts`.

M9 is complete only when all four steps are done and the files below are committed.

## 7. M10 (after the merges, GPU or overnight)

On the merged `main`, clean tree: `python -m evaluation.leakage`, then
`python -m evaluation.learning --model ollama/qwen2.5:3b --before v1 --after v3 --runs 5 --seed 42`
(`docs/experiments/runbook_windows.md`, M10; Colab variant in `runbook_colab.md`).

## 8. Result files still required

Upload every file unchanged to the project thread, or push only these new files to `claude/project-thread-zrt1fx`
(never edit an existing file in `results/` or `evaluation/judge/`). Each is verified before it is reported.

| Milestone | Files |
| --- | --- |
| M7 r2c | `evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv`, `_r2c_B.csv`, both `_procedure.txt` notes, `results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2_r2c.json`, and `results/judge_kappa_ollama-qwen2.5-3b_<timestamp>.json` if both sheets were accepted |
| M8 | `evaluation/user_study/sessions.csv`, `sus.csv`, `results/user_study_<stamp>.json` |
| M9 | received: phase 1 and phase 2 (`..._20261220_085944`). Still needed: `sim_m9_tool-errors_<D>.json`, `sim_m9_escalation-spike_<D>.json`, `sim_m9_latency_<D>.json`, `sim_m9_injection_<D>.json`, the six PNGs in `docs/screenshots/m9/` |
| M10 | the `results/learning_*` file and both arms' run files it names |

## 9. Rules that apply to everyone

Do not merge. Do not change `.env.example`, `docker-compose.yml`, `common/config.py` or anything under `agent/`,
`mcp_server/`, `common/`, `document_processing/`. Do not rerun M1-M6 or the M7 sampling and judging. Never pass
`--overwrite`. Infrastructure failures count as failures. Never commit `.env` or keys.
