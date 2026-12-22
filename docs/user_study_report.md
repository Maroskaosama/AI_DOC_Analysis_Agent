# User study report (C3, milestone M8)

**Status, Dec 22 2026: final. The official C3 rubric line is met; the team's own usability protocol is not complete.**
Six participants (T1-T6) tested the app. SUS was not collected, and the recorded times are unreliable (section 5.3).
On the sheets, tasks 2 and 3 say "no"; Maro clarified after the sessions that this was the participant's payment
decision, not a failed task. The original values are shown beside the scores. Nothing here is estimated or filled in.

| Kind of statement | Source | Marked as |
| --- | --- | --- |
| Verified | the six audit exports, unchanged, SHA-256 recorded | **[audit]** |
| As recorded | the six recording sheets, unchanged, SHA-256 recorded | **[sheet]** |
| Explained afterwards, not visible in the sheets or logs | Maro, Dec 22, after the sessions | **[clarified]** |
| Not collected or not recorded | SUS forms, quotes, notes, set-up confirmation | **[missing]** |
| Reading of the evidence, not a measurement | the authors | **[interpretation]** |

Regenerate every number: `python -m evaluation.user_study_audit` (audit log, and the sheets checked against it) and the
command stored in `results/user_study_20261222T213353Z.json` (task scores).

## Official rubric and internal protocol, kept apart

**Official C3 rubric:** "User controls autonomy; confidence shown; graceful failure; tested with 5+ users."

| Requirement | Met? | Evidence | What to know |
| --- | --- | --- | --- |
| User controls autonomy | yes | Manual / Assist / Agent switch in `app/main.py`, policy in `agent/planning.py`; `test_manual_mode_only_plans`, `test_assist_mode_stops_on_a_broken_tool` | All six needed help with this task (task 3) |
| Confidence shown | yes | confidence badges with reasons on answers, fields, findings and requirements (`app/main.py`, `app/components.py`); `test_badge_thresholds_and_reasons` | No participant feedback on the badges was recorded |
| Graceful failure | yes | failure card with the failed tool, attempts and next steps; `test_failure_and_guard_stop_details` | All six needed help in this task (task 5) |
| Tested with 5+ users | yes | six participants, five tasks each: recording sheets, audit exports, `results/user_study_20261222T213353Z.json` | The rubric does not name SUS, times or a success threshold |

This is the team's reading of the evidence; the grade is the examiner's.

**Internal protocol** (`docs/user_study.md`), stricter than the rubric and set by the team:

| Measure | Status |
| --- | --- |
| Task success and help, five tasks, 5+ testers | collected, six testers |
| Task completion times | recorded, unreliable, not reported |
| SUS questionnaire | **not collected** |
| Quotes, open questions, session notes | not recorded |

**Acceptance rule changed on Dec 22.** The team's protocol and its scoring script counted a tester as complete only with a
SUS row, and while this report was being prepared the submission check was set to the same rule. Maro then decided to
finalise on the official rubric line, because the rubric does not require SUS. The check now needs five testers with
all five tasks, and lists the missing SUS on its own line as NOT MET. The change was made after it was known that SUS
was missing. (On `main` the check had counted any five tester codes in a results file.)

## Abstract

AI Doc checks invoices against purchase orders and sends uncertain results to a person. Six participants
did five tasks in the running app. The app's audit log shows that
the agent escalated the invoice check 12 times, each time naming both differences the protocol expects, and that
participants recorded 11 decisions, all rejections; each of the six rejected the incorrect invoice at least once
[audit]. This supports the approval step of the design. All 30 tasks were completed, but only 12 (40%)
independently; 18 (60%) needed help [sheet, clarified]. Under the facilitator script's criteria the score is 80%. The
recorded times conflict with the log and are not reported. Perceived usability was not measured, because SUS was not
collected.

## 1. Aim and questions

Rubric C3 asks that the user controls autonomy, that confidence is shown, that failure is graceful, and that the
app is tested with five or more users. The first three are built and tested in code; this study addresses the fourth.

| Question | Measured by | Answerable now? |
| --- | --- | --- |
| U1. Can people complete the five core tasks? | task success (yes / partly / no) | yes, with the clarification in section 5.2 |
| U2. How long do the tasks take, and how often is help needed? | seconds, asked-for-help | help yes; times no, section 5.3 |
| U3. How usable do people find the app? | System Usability Scale (Brooke, 1996) | no, SUS not collected |
| U4. When the agent escalates a faulty invoice, what do people decide? | audit log | yes, section 5.1 |

## 2. Methodology

**Design.** Moderated, task-based usability test, one participant at a time, thinking aloud, with no comparison
group. Protocol: [`user_study.md`](user_study.md); printed kit: [`user_study_kit/`](user_study_kit/).

**Planned set-up.** The frozen configuration (`ollama/qwen2.5:3b`, prompt v3, guards on), autonomy starting on
Agent. These values are pre-printed on the recording sheet, and the exports do not record them, so the set-up actually
used is not independently confirmed.

**Planned measures.** Per task: success, seconds from the end of the instruction to "done", asked for help, one
quote. After the tasks: the ten SUS statements and two open questions. Scoring is fixed in
`evaluation/user_study.py`: success counts 1 / 0.5 / 0, times are medians, and a participant counts as complete
only with all five tasks and a SUS row.

**Audit evidence.** The Audit log page was exported once per participant. It records two events only: an
escalation by the agent and a decision by a person. Answered questions, Manual-mode plans, failed tasks, help and
start times leave no row. **A task missing from the exports is therefore not evidence that it was not done.**

**Verification of the exports.** The six files are stored byte for byte in
[`evaluation/user_study/audit_exports/`](../evaluation/user_study/audit_exports/) with `SHA256SUMS`. The script checks
the hashes, the columns, that IDs and times rise together, that each file holds decisions by exactly one tester
code, and that each decision follows an escalation of the same check.

**Recording sheets.** The six PDFs are stored unchanged in
[`evaluation/user_study/recording_sheets/`](../evaluation/user_study/recording_sheets/) and copied cell by cell into
`evaluation/user_study/sessions.csv`, except the success values of tasks 2 and 3 (section 5.2). One reading was needed: T4 task 4 is written "6..67" and copied as 6.67, confirmed by Maro on Dec 22. The
files were last edited between 21:07 and 21:18 UTC, after the last session (20:53 UTC). Maro confirmed on Dec 22 that
they were typed from notes made during the sessions, and that the seconds were taken with a stopwatch.

**Ethics.** The kit provides an information sheet and consent form, and files use codes only. The exports and the
sheets contain no names, signatures or contact details. Whether all six consent forms were signed is not confirmed here [missing].

## 3. Participants

Six codes, T1-T6, one more than the five planned [audit]. All six are recorded as students [sheet]. Experience with
invoices and recruitment are not recorded [missing]. The C1 timing study also used codes T1-T4, but there T3 was a
doctor and T4 a parent, so at least those two codes are different people here. Whether T1 and T2 are the same people
is not known; it matters because C1 used the same invoice and purchase order.

The log identifies a person only by the code typed in the "Your name" field. It shows six codes, not
independently that they are six different people.

## 4. Tasks

| # | Task (read aloud) | Tests | Evidence in the exports |
| --- | --- | --- | --- |
| 1 | Ask when the invoice must be paid and check where the answer comes from | citations, confidence | none: answers are not logged |
| 2 | Check the invoice against the purchase order; decide whether it can be paid | comparison, escalation, approval | escalations and decisions, all six |
| 3 | Set the app to only propose a plan, then run the same check | autonomy control | none that proves it, see below |
| 4 | Check whether the contract requires insurance | requirement check | none |
| 5 | Ask the payment date again with the search tool broken | graceful failure | none: failed questions are not logged |

Each participant has **two** escalations of the same check. The second may belong to task 3, for example by pressing
"Run this plan" after a Manual plan, or may be a repeat of task 2 [interpretation]. The log does not store the mode,
so it is not counted as task 3 evidence.

## 5. Quantitative results

### 5.1 Verified from the audit log [audit]

| Tester | Audit IDs | First to last event (UTC, Dec 22) | Escalations | Decisions | Seconds from escalation to decision |
| --- | --- | --- | --- | --- | --- |
| T1 | 1-4 | 18:27:29 to 18:36:19 | 2 | 2 reject | 233.7, 52.1 |
| T2 | 5-8 | 18:49:46 to 18:56:19 | 2 | 2 reject | 18.7, 19.3 |
| T3 | 9-11 | 19:04:45 to 19:06:03 | 2 | 1 reject | 24.9 |
| T4 | 1-4 | 19:57:53 to 19:59:13 | 2 | 2 reject | 17.3, 19.2 |
| T5 | 1-4 | 20:43:40 to 20:46:50 | 2 | 2 reject | 67.6, 34.1 |
| T6 | 5-8 | 20:52:26 to 20:53:36 | 2 | 2 reject | 21.0, 11.8 |
| **Total** | | | **12** | **11 reject, 0 approve** | median 21.0 (11.8 to 233.7) |

- **Agent:** all 12 escalations name both expected differences (paper 12.50 vs 12.00; total 256.50 vs 250.80, 2.27%)
  and give the same reason, a total difference above the tolerance.
- **People:** all six rejected the invoice at least once, which is the expected decision (reject or hold). No one
  approved it.
- **Open item:** T3's second escalation (ID 11, 19:06:03) has no decision in the export. It may have been left
  undecided or decided after the export was taken.
- **The interval is not a completion time.** It starts when the agent's result is logged, so it leaves out reading
  the task, uploading, asking and waiting for the model.

### 5.2 Task success and assistance [sheet, clarified]

| Task | n | Written on the sheets | Completed | Independently | With help |
| --- | --- | --- | --- | --- | --- |
| 1. Payment date with source | 6 | yes, all six | 100% | 100% | 0% |
| 2. Invoice vs purchase order, decide | 6 | **no**, all six | 100% [clarified] | 0% | 100% |
| 3. Switch to plan only | 6 | **no**, all six | 100% [clarified] | 0% | 100% |
| 4. Contract insurance | 6 | yes, all six | 100% | 100% | 0% |
| 5. Broken search tool | 6 | yes, all six | 100% | 0% | 100% |
| **All tasks** | 30 | 60% yes (18 of 30) | **100%** (30 of 30) | **40%** (12 of 30) | **60%** (18 of 30) |

**The clarification.** Maro stated on Dec 22, after the sessions, that "no" was the participant's decision that the
invoice cannot be paid, and that participants completed tasks 2 and 3. For task 2 the audit log agrees: all six
rejected the invoice. For task 3 nothing in the log confirms or contradicts it. `sessions.csv` holds the scored
values; the sheets keep the original ones.

**Score under the original criteria.** The facilitator script, written before the sessions, gives "partly" for task 3
when a hint is needed to find the switch, and "yes" for task 5 only without help. The sheets do not say what help was
given. Counting every helped attempt at tasks 3 and 5 as "partly" gives **80%** (24 of 30). The criteria themselves were
not changed. The 100% should not be quoted without the 40% independent completion and this 80%.

**SUS: not collected.** No participant filled in the questionnaire that was planned. No score is reported or estimated.

### 5.3 The sheets against the other evidence

| Check | Result |
| --- | --- |
| Task 2 time | For five of six (all but T2) the recorded time is shorter than even the shortest logged interval between escalation and decision, which is only a part of the task. |
| Task 5 time | T1, T3 and T6 all have 1.3 s. The app waits 1.5 s between its three attempts before it shows the failure, so 1.3 s cannot cover the task. |
| Task 5 success | "Yes" with help for all six, although the protocol's "yes" requires no help (section 5.2). |
| Identical pattern | Success and help are the same for all six participants on every task. |
| Start times | 8:00 to 10:30, every 30 minutes. Read as evening local time (UTC+2), T1-T4 and T6 fit the log. T5 is logged from 20:43 UTC, 13 minutes after T6's recorded start. |

**Consequence.** The recorded times are not reported as completion times. They were taken with a stopwatch
(confirmed by Maro on Dec 22), but that does not explain the conflicts above, so the start and stop points remain
unclear. As written on the sheets, for the record only, the medians are 14.7, 17.1, 18.9, 6.5 and
1.9 s for tasks 1 to 5. The results file keeps the recorded seconds, reports no median and marks the timing unreliable.

## 6. Qualitative feedback

The quote column and the notes field are empty on all six sheets. The only participant text available is the optional
note typed with a decision: 7 of 11 decisions have one [audit].

| Tester | Notes, as typed |
| --- | --- |
| T1 | "the invoice and purchase order contain discrepancies."; "high mismatch" |
| T2 | "MISMATCH"; "MISMATCH" |
| T3 | "MISMATCH" |
| T4 | none |
| T5 | "mismatch" (first decision only) |
| T6 | "mismatch" (first decision only) |

Every note gives the mismatch as the reason, in line with the escalation shown [interpretation]. None names the item
or the amount, and none comments on usability, trust or the confidence badge. Spoken quotes and answers to the two
open questions are [missing].

## 7. Limitations

1. **SUS was not collected and the times are unusable**, so U3 has no answer and U2 only half of one.
2. **Success depends on a clarification.** The 100% for tasks 2 and 3 rests on a statement made after the sessions,
   supported by the log for task 2 only. All participants have the same score on every task, so success does not
   separate easy from hard tasks; the help column does.
3. **One check only.** All evidence concerns one invoice with a known error. With no correct invoice in the task,
   the data cannot tell careful review from rejecting whatever is escalated.
4. **Agreement is not independent.** Participants decided after reading the agent's finding, so 11 rejections do not
   measure whether they would have found the error alone.
5. **The set-up may have changed between sessions.** In T1-T4 the summary says the code filled in the invoice and
   PO numbers "the model left out"; in T5-T6 it does not. Generation runs at temperature 0 on the same files, so a
   different model, prompt or machine is possible, but so is run-to-run variation. The cause is unknown.
6. **Three audit stores.** IDs restart at T4 and at T5, so the database was new or reset twice (T1-T3, T4, T5-T6).
   Events recorded in a store after its last export would not be visible here.
7. **Short windows.** Logged activity spans 1 to 9 minutes per participant, and the file names place the exports about
   1 to 9 minutes after the last event. The protocol plans about 30 minutes. The sheets record all
   five tasks for everyone, but tasks 1, 4 and 5 leave no audit rows, so the log cannot confirm them.
8. **Small convenience sample**, all students, none known to work in accounts payable. Six people can reveal problems; they cannot support
   population estimates.

## 8. Conclusions

The audit log verifies one part of the design with six participant codes: the agent escalated the faulty invoice
every time, gave the right differences, and left the decision to a person, and every participant rejected it. That
supports the approval gate (C13) and the escalation part of C3.

Participants completed every task, but only the two simple questions (payment date, insurance) without help. Everyone
needed help to check and decide on the invoice, to switch to plan-only mode, and to deal with the broken tool. Those
are the parts of the app that carry autonomy control and graceful failure, so they are the first to improve
[interpretation].

**Official rubric:** all four C3 requirements have evidence, with six participants for "tested with 5+ users".
**Internal protocol:** incomplete, because SUS was not collected and the times are unreliable. The study therefore says
who could finish the tasks and with how much help. It does not say how fast, or how usable people found the app.

## 9. What is still unknown

1. When the stopwatch was started and stopped, and what help was given in tasks 2, 3 and 5.
2. The model and prompt version really used, and what changed before T4 and before T5.
3. Whether T3 decided on the second escalation, and whether all consent forms were signed (the forms themselves stay
   out of the repository).

## Reference

Brooke, J. (1996). SUS: a "quick and dirty" usability scale. In P. W. Jordan, B. Thomas, B. A. Weerdmeester and
I. L. McClelland (Eds.), *Usability Evaluation in Industry* (pp. 189-194). Taylor & Francis.
