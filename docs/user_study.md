# C3 user study: 5+ testers with the running app

Rubric C3 asks for: the user controls autonomy, confidence is shown, failures are graceful, and the app is
**tested with 5+ users**. The first three are built (Phase 1: Manual / Assist / Agent toggle, confidence badges,
failure cards). This protocol covers the last one. It needs real people, so the team runs it; nothing here
can be simulated. Run it with the **frozen configuration** (`docs/frozen_config.md`: `ollama/qwen2.5:3b`,
prompt v3, guards on), which is the compose default; exact PowerShell commands: `docs/experiments/runbook_windows.md`, M8.

The C1 manual baseline is already measured (4 testers, `evaluation/user_study/c1_baseline.csv`), so the C3
sessions are app-only: nobody repeats the manual tasks A and B. Printable kit (participant sheet with consent,
task card, facilitator script, recording sheet, SUS): the project's `study_materials/C3_final/` folder.

## Before the session
- `docker compose up -d` and open http://localhost:8501; run one question so the model is loaded (first answer
  takes 30–60 s on a CPU).
- Grafana open in another window (http://localhost:3000): every tester session shows up with `source=user`.
- Give each tester a code (T1…T5). No names in any file.
- Files: the same set as the timing study (`1_invoice_INV-2041.pdf`, `2_purchase_order_PO-0815.pdf`,
  `5_delivery_receipt_GRN-5531.xlsx`) plus `4_contract_SA-325.pdf` for task 4 (clause 4 requires the supplier to
  insure the goods during transport, so the expected verdict is "satisfied" with a citation).

## Tasks (read each one aloud; do not demonstrate)
| # | Task | Success when | Tests |
| --- | --- | --- | --- |
| 1 | "Ask the app when the invoice must be paid, and check where the answer comes from." | correct date + tester opens the citation | citations, confidence |
| 2 | "Check the invoice against the purchase order. Decide whether it can be paid." | tester finds the price mismatch and uses the escalation / approval card | comparison, escalation, approval gate |
| 3 | "Switch the app so it only proposes a plan, then run the same check." | tester switches to Manual and reads the plan | autonomy control |
| 4 | "Check whether the contract requires insurance." | correct verdict with evidence | requirement check |
| 5 | Facilitator breaks the search tool (`docker compose exec mcp python -c "import json; open('/srv/data/faults.json','w').write(json.dumps({'search_document':'error'}))"`, or `make break-search`), then: "Ask the payment date again." | tester understands the failure card without help; fix with `docker compose exec mcp rm -f /srv/data/faults.json` (`make fix-tools`) afterwards | graceful failure |

Record per task: success (yes / partly / no), time to complete, whether the tester asked for help, and one quote.

## After the session: SUS (System Usability Scale)
Score 1 (strongly disagree) to 5 (strongly agree):
1. I think that I would like to use this system frequently.
2. I found the system unnecessarily complex.
3. I thought the system was easy to use.
4. I think that I would need the support of a technical person to be able to use this system.
5. I found the various functions in this system were well integrated.
6. I thought there was too much inconsistency in this system.
7. I would imagine that most people would learn to use this system very quickly.
8. I found the system very cumbersome to use.
9. I felt very confident using the system.
10. I needed to learn a lot of things before I could get going with this system.

SUS = 2.5 × (Σ(odd items − 1) + Σ(5 − even items)); 68 is average, 80+ is good.

Plus two open questions: "When did you trust the answer, and when not?" and "Was the confidence badge useful?"

## Recording and scoring (Dec 19)
Record straight into the facilitator sheets instead of (or as well as) the table below:

```powershell
python -m evaluation.user_study template      # evaluation/user_study/sessions.csv and sus.csv (never overwrites)
python -m evaluation.user_study report --model ollama/qwen2.5:3b --prompt-version v3   # validate + score -> results/user_study_<stamp>.json
```

`sessions.csv` has one row per tester and task: `mode` = `app` (tasks 1-5 above, `success` yes / partly / no) or
`manual` (C1 baseline tasks A / B from `docs/timing_sheet.md`, with `found` and `false_alarms`); `seconds`,
`asked_help`, `quote`. `sus.csv` has one row per tester with q1..q10 (1-5). The report computes SUS per tester and
mean, success rate, median time and help rate per task, and the C1 baseline recall and time; it rejects names
(codes T1, T2, ... only), e-mails or phone numbers in quotes and out-of-range values, says whether the 5-tester
bar is met, and never fills in missing testers. It prints the table below ready to paste.

## Results
**Official C3 rubric line "tested with 5+ users": met** with six participants. **Internal protocol: incomplete** (SUS not
collected, times unreliable). 30 of 30 tasks completed: 12 independently (40%), 18 with help (60%); 80% under the
facilitator script's criteria. The sheets say "no" for tasks 2 and 3; Maro clarified afterwards that this was the payment
decision, not a failure. Full report: [`user_study_report.md`](user_study_report.md); scores: `results/user_study_20261222T213353Z.json`.

**Acceptance rule changed on Dec 22, after the sessions:** C3 is judged on the official rubric line, which does not
name SUS (Maro's decision), not on this protocol. The submission check needs five testers with all five tasks and lists the missing SUS
separately as NOT MET. The task success criteria above are unchanged.

| Tester | Background | T1 | T2 | T3 | T4 | T5 | SUS | Audit log, invoice check |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| T1 | Student | yes | yes, with help (sheet: no) | yes, with help (sheet: no) | yes | yes, with help | not collected | 2 rejections |
| T2 | Student | yes | yes, with help (sheet: no) | yes, with help (sheet: no) | yes | yes, with help | not collected | 2 rejections |
| T3 | Student | yes | yes, with help (sheet: no) | yes, with help (sheet: no) | yes | yes, with help | not collected | 1 rejection, 1 without a recorded decision |
| T4 | Student | yes | yes, with help (sheet: no) | yes, with help (sheet: no) | yes | yes, with help | not collected | 2 rejections |
| T5 | Student | yes | yes, with help (sheet: no) | yes, with help (sheet: no) | yes | yes, with help | not collected | 2 rejections |
| T6 | Student | yes | yes, with help (sheet: no) | yes, with help (sheet: no) | yes | yes, with help | not collected | 2 rejections |

Check: `python -m evaluation.user_study_audit`. Model and prompt version are pre-printed on the sheets
(ollama/qwen2.5:3b, v3), not independently confirmed.

Turn the three most common problems into issues (and, where they come from real traces, into C11 root-cause
analyses).
