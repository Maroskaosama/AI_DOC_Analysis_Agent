# Final plan, Dec 22-24: M8, merges, M10, final submission

Deadline: **Thursday Dec 24, 2026.** Dec 22 practical work, Dec 23 report and presentation, Dec 24 final checks and
submission. Times are estimates for one person unless stated. Nothing here is merged, run or changed without
Maro's approval where marked **[approval]**.

This file replaces the "what next" parts of `team_handoff_dec20.md` and `readiness_dec20.md`; those stay as dated
records.

## 1. Status on Dec 21 (evening)

| Milestone | Rubric | Status | Evidence |
| --- | --- | --- | --- |
| M1-M3 | C2, C6, C11 | done | `results_consolidated.md` |
| M4 prompt v3 + freeze | C7, C11 | done, runtime frozen at `059f78d` | `docs/frozen_config.md` |
| M5 ablation | C8 | done, single agent kept (ADR 0003) | `results/ablation_*_colab.json` |
| M6 red team | C12 | done (custom suite 0/30 off and on; DeepTeam reviewed, RCA 0009) | `results/security/` |
| M7 judge vs humans | C9 | **executed, target not met**: r2c sheets accepted, judge κ 0.4753 (A) / 0.4490 (B), 0.4673 consensus; labellers Maroska and Marcillino, separately, no AI (confirmed by Maro Dec 21; no written procedure notes) | `m7_judge_kappa.md` 5c |
| M8 user study | C3 | **done for the official rubric line** (Dec 22): six participants (T1-T6), 30 of 30 tasks completed, 12 independently and 18 with help (80% under the facilitator script's criteria; tasks 2 and 3 scored as clarified by Maro); all six rejected the faulty invoice in the audit log; internal protocol incomplete: SUS not collected, times unreliable (`results/user_study_20261222T213353Z.json`, `results/c3_audit_evidence.json`) | `docs/user_study_report.md` |
| M9 simulation, drift, alerts | must-have, C10 | **executed**: 1,470 sessions, drift detected, all four alerts seen firing; Grafana 34/40 queries with data | `m9_simulation.md` |
| Unseen rehearsal | live check | done: 2/4 pass, RCA 0010 (not part of any benchmark) | `results/unseen_rehearsal/` |
| M10 held-out, v1 vs v3, 5 runs | C7, C9 | **done Dec 22** at `c504cc2`: v1 and v3 both 90% task success, 95% escalation accuracy, 0% hallucination (0/15 scored QA runs), 0% infrastructure failures; v3 did not improve held-out task success | `results/learning_ollama-qwen2.5-3b_v1-v3_c504cc2.json`, report 3.9c |
| CI blocks a regression | C9 | **done Dec 24**: `eval-gate` fails demo PR #25 (0.700 < 0.75); branch protection on `main` requires all 7 checks with no bypass, PR #25 blocked, screenshots saved, PR #25 closed unmerged | `docs/submission/ci_regression_evidence.md` |

## 2. Dec 22 timeline

| Time (Cairo) | What | Who | Needs |
| --- | --- | --- | --- |
| 09:00-09:45 | M8 setup and warm-up (section 3) | Maro or teammate | laptop, Docker |
| 09:45-13:15 | M8: 5 testers, 30-40 min each | facilitator | 5 participants |
| 13:15-13:45 | M8 report, upload the files | facilitator | — |
| any time, in parallel | **[approval]** merges #18 → #22 → #23 → #21 (section 4), about 1 h with CI | Maro (or Claude after approval) | GitHub |
| after the merges | tag `final-freeze`; M10 on Colab, about 1 h with setup (section 5) | Maro | Colab T4 |
| after the merges | CI regression demo PR, about 20 min (section 6) | Maro | GitHub |
| evening | final verification (section 7), about 30 min | Maro + Claude | — |

M8 does not depend on the merges: it runs the same frozen runtime on PR #23's branch.

## 3. M8: user study with 5 real participants (C3) — laptop, Docker, no GPU

Rules: five real people, each gives consent first; anonymous codes T1-T5 only, no names, e-mails or phone numbers
in any file; nobody's answers are filled in afterwards. If fewer than 5 testers come, report the number that came;
the report script says whether the 5-tester bar is met and never fills a missing tester.

Materials (in Git, `docs/user_study_kit/`): `1_participant_information_and_consent.md`, `2_tester_task_card.md`
(tasks 1-5 and their success criteria), `3_facilitator_script.md` (timing and what to observe),
`4_session_recording_sheet.md`. Printable PDFs, the SUS sheet and the four upload files are in
`C3_final_kit.zip` (project files, `handoff/`). Method and SUS scoring: `docs/user_study.md`.

**Once, before the first tester** (PowerShell, in the repository folder; quit the native Ollama app and its tray
icon first):

```powershell
git fetch origin; git checkout -q claude/project-thread-zrt1fx; git pull -q
git status --porcelain                                    # must print nothing
Remove-Item Env:LLM_TOOL_TIMEOUT_S, Env:TOOL_TIMEOUT_S, Env:FAULT_TIMEOUT_EXTRA_S, Env:PROMPT_VERSION -ErrorAction SilentlyContinue
$env:LLM_MODEL = "ollama/qwen2.5:3b"
docker compose up -d --build
docker compose ps                                         # app, mcp, ollama up; ollama-pull exited 0
docker compose exec -T app python -c "from common.config import get_settings as g; s=g(); print(s.llm_model, s.prompt_version)"
#   must print: ollama/qwen2.5:3b v3
docker compose exec -T app python -m scripts.smoke_qa     # warms the model; prints a cited answer
docker compose exec mcp rm -f /srv/data/faults.json       # no tool left broken
python -m evaluation.user_study template                  # sessions.csv / sus.csv headers; never overwrites
```

**Per tester** (`3_facilitator_script.md`):

1. Consent sheet read and signed on paper (the paper stays with the team; only the code goes in any file).
2. Fresh browser window at http://localhost:8501, the four files from the kit, tasks 1-4 read aloud, a stopwatch
   per task. Record success (yes / partly / no), seconds, whether they asked for help, one short quote.
3. Tool failure and recovery (task 5): break the search tool, ask the task, then fix it:

   ```powershell
   docker compose exec mcp python -c "import json; open('/srv/data/faults.json','w').write(json.dumps({'search_document':'error'}))"
   # task 5: "Ask the payment date again." Observe: does the app show the failure card and does the tester recover?
   docker compose exec mcp rm -f /srv/data/faults.json
   ```

4. SUS questionnaire (10 items, 1-5).
5. Copy the recording sheet into `evaluation\user_study\sessions.csv` (one row per task: `tester` T1-T5, `background` (a few words, no
   identifying detail), `mode` `app`, `task` 1-5, `success`, `seconds`, `asked_help`, `quote`; `found` and `false_alarms` empty) and the SUS
   answers into `evaluation\user_study\sus.csv` (q1..q10).

**After the last tester:**

```powershell
python -m evaluation.user_study report --model ollama/qwen2.5:3b --prompt-version v3
#   validates the sheets (codes only), scores task success and SUS, states whether the 5-tester bar is met,
#   writes results\user_study_<stamp>.json ("kind": "human")
```

Upload `sessions.csv`, `sus.csv` and `results\user_study_<stamp>.json` unchanged. Claude verifies the scores from
the sheets and fills `docs/user_study.md`.

## 4. Integration: #18 → #22 → #23 → #21 **[approval]**

State on Dec 21 (checked through the GitHub API):

| PR | Head | Base | CI on the head | Mergeable | Relation |
| --- | --- | --- | --- | --- | --- |
| #18 Phase 3 | `f4c233c` | `main` | compose, eval-gate, secrets, tests: success | clean | `main` is its ancestor |
| #22 Phase 4 | `20dc919` | `main` | + redteam: success | clean | #18 is its ancestor |
| #23 this PR | this commit | `phase-4-security` | all five green at `e4943d4`; this commit to be checked | clean | #22 is its ancestor |
| #21 Phase 5 | `597e1cb` | `main` | + submission, clean-machine: success | clean | `main` is its ancestor; no runtime code |

Runtime freeze: `git diff --stat 059f78d HEAD -- agent mcp_server common document_processing app docker-compose.yml .env.example monitoring`
prints nothing. Later commits change only docs, results, tests and tooling (`evaluation/llm_judge.py`,
`evaluation/run_case.py`, `simulator/run.py`, `scripts/`).

Steps (`docs/merge_order.md`), each with a **merge commit**, never squash or rebase (results files name the commits
that produced them):

1. Merge #18 into `main`. Then on `main`: `pytest -q` and `make eval-gate` (or wait for CI on the next PR).
2. Merge #22 into `main` (its diff is now Phase 4 only). Same checks.
3. Retarget #23 to `main` (GitHub does it when `phase-4-security` is deleted; otherwise edit the base), wait for CI,
   merge. Same checks.
4. On #21: merge `main` into `phase-5-submission`, paste the rubric rows from `results_consolidated.md` into
   `docs/submission/rubric_evidence.md`, run `python -m scripts.results_report`, `python -m scripts.results_report --check`
   and `python -m scripts.verify_submission`; CI green; merge.
5. Tag the merge commit: `git tag final-freeze <sha>; git push origin final-freeze`.

The Phase 5 thread already trial-merged #21 with #23 (`e4943d4`): 470 passed, 2 skipped, verify 0 failures.

## 5. M10: final held-out run on Colab (C7, C9) — after step 5 above, never before

Rules: run only on the tagged merge commit, clean tree; held-out answers are never opened to look for fixes (read
only the summaries); results are reported as they are and change no choice; infrastructure failures count as
failures.

Cell 1 (Python):

```python
from google.colab import drive, userdata
drive.mount('/content/drive')
import os; os.environ['GH_TOKEN'] = userdata.get('GH_TOKEN')
```

Cell 2 (setup, a fresh clone of the tag):

```bash
%%bash
set -e
REPO=/content/AI_DOC_final; RES=/content/drive/MyDrive/AI_DOC_results; TAG=final-freeze
mkdir -p $RES/env
[ -d $REPO ] || git clone -q https://x-access-token:${GH_TOKEN}@github.com/Maroskaosama/AI_DOC_Analysis_Agent.git $REPO
cd $REPO && git fetch -q --tags origin && git checkout -q $TAG
# results/ and its checkpoints live on Drive, so a disconnect loses nothing; existing files are never overwritten
if [ ! -L results ]; then rsync -a --ignore-existing results/ $RES/ && rm -rf results && ln -s $RES results; fi
pip -q install -r requirements-dev.txt
command -v ollama >/dev/null || (curl -fsSL https://ollama.com/install.sh | sh)
pgrep -x ollama >/dev/null || (nohup ollama serve > /content/ollama.log 2>&1 &)
sleep 5 && ollama pull qwen2.5:3b
( date -u; nvidia-smi --query-gpu=name,driver_version --format=csv,noheader; ollama --version; python -V;
  git rev-parse HEAD; ollama list | grep qwen2.5 ) | tee $RES/env/env_m10_$(date -u +%Y%m%dT%H%M%SZ).txt
git status --porcelain -- agent mcp_server common evaluation document_processing    # must print nothing
python -m evaluation.run_eval --check --model ollama/qwen2.5:3b                      # must print READY
```

Cell 3 (leakage, then both arms, 20 held-out cases × 5 runs each, about 30-40 min on a T4):

```bash
%%bash
cd /content/AI_DOC_final
python -m evaluation.leakage                                                          # must pass
python -m evaluation.learning --model ollama/qwen2.5:3b --before v1 --after v3 --runs 5 --seed 42
# if Colab disconnects: run cells 1-2 again, then this cell; each arm resumes from its checkpoint on Drive
```

Cell 4 (summaries only, no per-case reading):

```bash
%%bash
cd /content/AI_DOC_final
python - <<'EOF'
import glob, json
for f in sorted(glob.glob("results/learning_ollama-qwen2.5-3b_v1-v3_*.json")):
    d = json.load(open(f)); print(f); print(json.dumps({k: v for k, v in d.items() if k != "cases"}, indent=1)[:3000])
EOF
python -m scripts.results_report                                                      # regenerates docs/results.md
```

Upload from `MyDrive/AI_DOC_results/`: the `learning_*` file, the two arm files it names, and `env/env_m10_*.txt`.
The v3 arm is the C9 final result (5 runs per case); v1 vs v3 is the C7 before/after.
`python -m scripts.final_eval --model ollama/qwen2.5:3b --prompt-version v3` is the single-arm fallback with the
same checks built in, if time runs short.

## 6. CI blocks a deliberate regression (C9) — after the merges, the PR is never merged

The team chose to open this PR itself after the merges.

```powershell
git checkout main; git pull
git checkout -b demo/ci-blocks-regression
git apply scripts\demo\ci_regression.patch       # switches off the quantity and unit-price checks
git commit -am "DEMO: deliberate regression (must be blocked by the eval gate; never merge)"
git push -u origin demo/ci-blocks-regression
```

Open a PR to `main` titled "DEMO: CI blocks a deliberate regression (do not merge)". Expected: `eval-gate` fails
(locally 28/40 = 70.0% against the 0.80 baseline minus 0.05). Screenshot the red check, then close the PR without
merging and delete the branch. `main` has no branch protection, so a red check does not block the merge button by
itself: either add the rule first (Settings → Branches → `main` → require `tests`, `eval-gate`, `secrets`,
`compose`, `redteam`), or say in the report that the gate fails the PR and the team's rule is never to merge red.

## 7. Final verification (Dec 22 evening or Dec 24 morning)

```powershell
git checkout main; git pull; git status --porcelain                  # clean
pip install -r requirements-dev.txt; pytest -q                       # all pass
make eval-gate                                                       # passes
python -m evaluation.leakage                                         # passes
python -m scripts.verify_submission                                  # 0 failures
python -m scripts.results_report --check                             # docs/results.md up to date
make security-check                                                  # red team both arms, ASR gate
docker compose down -v; docker compose up -d --build                 # clean start works (hard cap)
python -m scripts.grafana_check                                      # dashboards have data after `make simulate`
gitleaks detect --source . --log-opts="--all"                        # no secret in history (CI runs it too)
```

Reproducibility: every reported number names its command in its results file (`command`), with a fixed seed.

## 8. Dec 23: report and presentation

- Report: start from `docs/experiments/report_draft.md` and `docs/results.md`. Put the final rubric matrix from
  `results_consolidated.md` up front, with **met** separated from **executed, target not met** (C9 kappa) and from
  **pending** (anything left).
- Keep apart: fake-model simulations (M9), development evaluations (dev split), the unseen rehearsal (n = 4) and the
  held-out benchmark (M10).
- Limitations to state: DOC_012; numeric contradictions come back "unclear"; supplier not grounded (RCA 0008,
  0010); judge κ below target (r2c labeller provenance confirmed by Maro on Dec 21, no written procedure notes); Grafana 34/40 with drift, feedback and LLM-error
  panels empty in the Dec 21 window; the first escalation-spike run did not fire.
- Presentation: problem and baseline (C1), architecture (ADRs), results table, one RCA, monitoring screenshots,
  red team, limitations. Live demo rehearsal: `docker compose up`, one cited answer, break and fix a tool
  (`make break-search` / `make fix-tools`), one unseen case (say beforehand that it can fail and why), Grafana.

## 9. Dec 24: submit

Final `pytest -q` and `verify_submission` on the tag, then submit the repository link, the tag, the report and the
slides. No experiment is rerun on the day.
