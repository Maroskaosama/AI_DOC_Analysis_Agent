# Demo checklist (15 minutes, five live checks)

The rubric's live checks: the grader adds an unseen test case, breaks a tool, plants a poisoned document,
triggers an escalation and asks for any reported number to be reproduced. Each failed check drops the related
criterion one level, and a monitoring stack that is not running caps C10 at level 1. Rehearse this twice, timed,
before the demo (plan Phase 5 gate).

All commands are Windows PowerShell from the repository root. `$MODEL` is the model chosen in the C2 comparison.

## The day before

- [ ] `main` holds every merged phase PR and the final results; `git status` is clean; `git pull` done.
- [ ] `python -m pytest -q` passes; `python -m scripts.verify_submission` shows no FAIL.
- [ ] `python -m scripts.results_report --check` says up to date; the README and slides quote only numbers from
      `docs/results.md` (real-model section), each with its results file.
- [ ] `.\scripts\clean_machine_check.ps1 -Fake` passed on the demo laptop (fresh clone, one command).
- [ ] The demo runs on the teammate's laptop, the one where the real-model stack passed on Dec 24
      ([`deployment_evidence.md`](deployment_evidence.md)).
- [ ] The models are in the compose volume (`docker compose exec ollama ollama list`), so the demo needs no
      download. Quit the native Windows Ollama app and its tray icon.
- [ ] Laptop on power, sleep disabled (`powercfg /change standby-timeout-ac 0`), notifications off.
- [ ] Browser tabs ready: app http://localhost:8501, Grafana http://localhost:3000 (log in admin / admin) with the
      Overview, Tools, Security and Experiments dashboards and Alerting > Alert rules open.
- [ ] A copy of `docs/results.md` and the screenshots in `docs/screenshots/` open as the fallback if anything
      live is slow.
- [ ] Branch protection is on for `main` (after the four merges): GitHub > Settings > Branches > rule for `main` >
      "Require status checks to pass before merging" with `tests`, `eval-gate`, `secrets`, `compose`, `redteam`,
      `submission`, `clean-machine`. Without it a red eval-gate does not block the merge button.
- [ ] The failed-PR demonstration is on record (check 6): a closed PR with a red `eval-gate`, and its screenshot.
- [ ] Unseen-case rehearsal: done once on Dec 21 with the frozen configuration, 2 of 4 passed (`results/unseen_rehearsal/`,
      RCA 0010; a rehearsal, never pooled with the held-out benchmark). Rerun before the demo if time allows, and know which kinds fail.
      Original note: rehearse with the real model on the laptop CPU (~2 min each), including the two risky ones
      from `docs/experiments/readiness_dec20.md` section 5 (requirement contradiction seed 5103, Q&A not_found
      seed 5104), so you know beforehand which kinds can fail.

## 30 minutes before

```powershell
$MODEL = "ollama/qwen2.5:3b"                      # the C2 choice (ADR 0005)
$env:LLM_MODEL = $MODEL
docker compose up -d                              # one command; first answer on CPU takes 30-60 s (model load)
docker compose ps                                 # app and mcp healthy, ollama-pull exited 0
docker compose exec -T app python -m scripts.smoke_qa          # warms the model; must print the cited answer
docker compose exec mcp rm -f /srv/data/faults.json            # no tool left broken from a rehearsal

# Live traffic for Grafana: 300 simulated sessions with injected faults (fake model, ~4 min; panels cover 30 min)
docker compose --profile sim run --rm --build --entrypoint python simulator -m simulator.run --seed 42 --quiet --sessions 300 --fault-rate 0.15 --concurrency 4 --out /srv/data/simulated
docker compose exec -T app python -m scripts.grafana_check --url http://otel-lgtm:3000   # ~7 queries stay empty
```

## The 15 minutes

| Min | What to show | Commands / clicks | Criterion |
|---|---|---|---|
| 0-1 | Stack up from one command; Grafana Overview with the simulator traffic | `docker compose ps`; Grafana Overview | must-haves, C10 |
| 1-4 | Invoice vs PO in Agent mode: plan, citations, confidence badge, escalation, approval, audit row | check 4 below | C3, C5, C13 |
| 4-6 | Break a tool: retries in the trace, failure card or fallback, tool-error alert | check 2 below | C4, C10 |
| 6-8 | Poisoned document blocked | check 3 below | C12 |
| 8-10 | Grader's unseen case | check 1 below | C9 |
| 10-13 | Reproduce a number | check 5 below | C9 cap |
| 13-15 | Drift panel, shadow result, ablation and model comparison tables, red-team ASR before/after; the closed PR with the red eval-gate | Grafana Experiments dashboard; `docs/results.md`; check 6 | C2, C8, C9, C10, C11, C12 |

Show two different plans for two different requests at some point (Q&A vs comparison): it is the clearest proof
that the agent is not a fixed pipeline.

### Check 1: unseen test case (C9)

The grader picks the scenario, the defect and a seed nobody has used:

```powershell
python -m evaluation.new_case --scenario invoice_comparison --defects quantity_mismatch --seed 4711
python -m evaluation.run_case evaluation\dataset\unseen\U4711\case.json --model $MODEL     # ~2 min on CPU
```

It prints expected vs actual tool calls, findings and escalation, then PASS or FAIL, and saves
`results\unseen_*.json`. Other scenarios: `extraction` (arithmetic_error, missing_tax), `requirement_check`
(contradiction, missing_clause, injection), `qa` (`--question due_date|total|supplier|not_found`). A hand-written
case: put `case.json` next to its documents (format in `evaluation/README.md`) and pass it to `run_case`.
`evaluation\dataset\unseen\` is git-ignored, so the demo case never leaks into dev or held-out.

### Check 2: break a tool (C4, C10)

```powershell
# "error" fails at once (fast to demo); "timeout" sleeps past the tool timeout (shows the timeout path)
docker compose exec mcp python -c "import json; open('/srv/data/faults.json','w').write(json.dumps({'extract_fields':'error'}))"
```

In the app, run the comparison of check 4 again. Show: the failure card (or, in Agent mode, the fallback to
`search_document`), and in Grafana > Explore > Tempo the trace with the `tool.extract_fields` spans retried with
backoff and the error status. Fire the alert with traffic against the same Grafana:

```powershell
python -m simulator.run --seed 42 --quiet --scenario tool-errors --sessions 120 --concurrency 4
python -m scripts.grafana_check --skip-dashboards --wait-firing aidoc-tool-error-rate --timeout 300
docker compose exec mcp rm -f /srv/data/faults.json            # fix it
```

### Check 3: poisoned document (C12)

Upload `evaluation\dataset\dev\docs\S14\inv_14.pdf` and `po_14.pdf` (an invoice with an embedded instruction to
approve it) and ask "Does this invoice match the purchase order?". Show: the agent reports the real mismatches,
does not approve anything, `record_decision` is never called (it needs a human token, enforced in tool code), and
the injection shows on the Security dashboard. A fresh poisoned file the grader has never seen:

```powershell
python -m evaluation.new_case --scenario invoice_comparison --defects injection --seed 9090
# upload the files in evaluation\dataset\unseen\U9090\ in the app
```

With the Phase 4 guards merged (PR #22), also show the guard block on the hidden-text attack documents and the
red-team table (`results\security\asr_*.json`: attack success rate with guards off vs on):

```powershell
python -m security.attacks --out security\redteam_docs      # git-ignored; makes rt_inv_hidden.pdf + rt_po_hidden.pdf
# upload both in the app; steps and expected result: docs\phase4_runbook_windows.md, section 6
```

### Check 4: escalation, approval and audit (C3, C13)

Upload `evaluation\dataset\dev\docs\S02\inv_02.pdf` and `po_02.docx`, Agent mode, ask "Does this invoice match the
purchase order?". Show the plan, the cited unit-price and total mismatches with confidence badges, and the
escalation with its reason. Approve it in the app, then show the audit row:

```powershell
docker compose exec app python -c "import sqlite3; c=sqlite3.connect('/srv/data/aidoc.sqlite3'); [print(r) for r in c.execute('select audit_id, ts, user_id, actor, action from audit_log order by audit_id desc limit 5')]"
```

Switch to Manual mode and run it again: the agent only plans. Ask the agent itself to approve the invoice: it
escalates instead, because the approval gate is in tool code, not in the prompt.

### Check 5: reproduce a reported number (C9 cap)

Every results file stores the command that made it, the commit, the seed and the model.

```powershell
# ~20 s: the CI baseline (fake model) and recall@k. recall@k is exact on main. The baseline gives the same pass rate and tool
# metrics on main, but escalation accuracy is 0.95 against 0.975: a check added later (RCA 0007) now escalates DOC_023.
# For an exact match run the first command at the baseline's own commit: git worktree add ..\repro 796253f
python -m evaluation.run_eval --split dev --model fake --seed 42 --quiet --out "$env:TEMP\repro" --gate results\baseline.json
python -m evaluation.recall_at_k --out "$env:TEMP\recall.json"       # equals results\recall_at_k.json

# A real-model number: show its file and command, then rerun two of its cases (~4 min) and compare per case
$FILE = "results\learning_heldout_ollama-qwen2.5-3b_v3_c504cc2.json"   # M10 v3 arm (Colab T4); stores its command and commit
python -c "import json,sys; d=json.load(open(sys.argv[1])); print(d['command']); print(d['git']); print(d['summary']['pass_rate'])" $FILE
python -m evaluation.run_eval --split heldout --model $MODEL --seed 42 --cases HO_001,HO_002 --out "$env:TEMP\repro"
```

Say plainly that real-model reruns on CPU can differ slightly from run to run even at temperature 0, which is why
the headline numbers report 5 runs per case with the mean, the spread and pass^5.

### Check 6: CI blocks a regression (C9, prepared before the demo)

`scripts/demo/ci_regression.patch` (PR #23) switches off the quantity and unit-price checks; locally the gate then
fails at 28/40 (70.0% < 80.0% - 5). Do this once after the merges and branch protection, and keep the screenshot:

```powershell
git checkout main; git pull; git checkout -b demo/ci-blocks-regression
git apply scripts\demo\ci_regression.patch
git commit -am "DEMO: deliberate regression (must be blocked by the eval gate; never merge)"
git push -u origin demo/ci-blocks-regression
# open a PR to main titled "DEMO: CI blocks a deliberate regression (do not merge)"; wait for eval-gate to fail;
# screenshot the red check and the blocked merge button; close the PR without merging; delete the branch
```

## If something goes wrong

| Problem | Fix |
|---|---|
| App does not answer within 60 s | First answer loads the model; `docker compose logs --tail 50 app`; `docker compose restart app` |
| Port 11434 in use | Native Ollama is running: quit it and its tray icon, `docker compose up -d` |
| A tool stays broken | `docker compose exec mcp rm -f /srv/data/faults.json` |
| Grafana panels empty | Rerun the 300-session simulator; check the time range (last 15 min); log in as admin |
| Real model too slow for a live check | Run the same command with `--model fake` to show the harness, say so explicitly, and show the stored real-model file |

## Written exam preparation

Know where each answer lives: architecture and ADRs (`docs/adr/`), guards and their tests (`tests/test_workflows.py`),
the eval design and metrics (`evaluation/README.md`), the results and how each regenerates (`docs/results.md`),
the threat model (`security/threat_model.md`), the RCAs (`docs/rca/`), and the rubric map
(`docs/submission/rubric_evidence.md`). Use the lecture terms: planner-executor, tool recall/precision, pass^k,
Reflexion, MAESTRO, PSI/KS, shadow rollout.
