# User study report (C3, milestone M8)

**Status, Dec 22 2026: incomplete.** The audit exports of six participants (T1-T6) are verified and analysed. The
facilitator recording sheets and the SUS questionnaires have not been received, so **task success, completion
times, assistance rates and SUS scores are not reported**. Nothing in this document is estimated or filled in.

| Kind of statement | Source | Marked as |
| --- | --- | --- |
| Verified | the six audit exports, unchanged, SHA-256 recorded | **[audit]** |
| Not available yet | recording sheets, SUS forms, session set-up notes | **[missing]** |
| Reading of the evidence, not a measurement | the authors | **[interpretation]** |

Regenerate every number: `python -m evaluation.user_study_audit` (compares with `results/c3_audit_evidence.json`).

## Abstract

AI Doc checks invoices against purchase orders and sends uncertain results to a person. The study plans
five tasks in the running app and a usability questionnaire; audit exports from six participants were received. The app's audit log shows that
the agent escalated the invoice check 12 times, each time naming both differences the protocol expects, and that
participants recorded 11 decisions, all rejections; each of the six rejected the incorrect invoice at least once
[audit]. This supports the approval step of the design. It does not show whether participants completed the other
tasks, how long tasks took, whether they needed help, or how usable they found the app [missing].

## 1. Aim and questions

Rubric C3 asks that the user controls autonomy, that confidence is shown, that failure is graceful, and that the
app is tested with five or more users. The first three are built and tested in code; this study addresses the fourth.

| Question | Measured by | Answerable now? |
| --- | --- | --- |
| U1. Can people complete the five core tasks? | task success (yes / partly / no) | no [missing] |
| U2. How long do the tasks take, and how often is help needed? | seconds, asked-for-help | no [missing] |
| U3. How usable do people find the app? | System Usability Scale (Brooke, 1996) | no [missing] |
| U4. When the agent escalates a faulty invoice, what do people decide? | audit log | yes, section 5.1 |

## 2. Methodology

**Design.** Moderated, task-based usability test, one participant at a time, thinking aloud, with no comparison
group. Protocol: [`user_study.md`](user_study.md); printed kit: [`user_study_kit/`](user_study_kit/).

**Planned set-up.** The frozen configuration (`ollama/qwen2.5:3b`, prompt v3, guards on), autonomy starting on
Agent. The exports do not record the model, prompt version or mode, so the set-up used is not confirmed [missing].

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

**Ethics.** The kit provides an information sheet and consent form, and files use codes only. The exports contain
no names or contact details [audit]. Whether all six consent forms were signed is not confirmed here [missing].

## 3. Participants

Six codes, T1-T6, one more than the five planned [audit]. Background, experience with invoices, and how
participants were recruited are not recorded [missing]. The C1 timing study also used codes T1-T4; whether these
are the same people is not known [missing], and it matters because C1 used the same invoice and purchase order.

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

### 5.2 Protocol measures [missing]

| Measure | Task 1 | Task 2 | Task 3 | Task 4 | Task 5 | Overall |
| --- | --- | --- | --- | --- | --- | --- |
| Success rate | not available | not available | not available | not available | not available | not available |
| Median time (s) | not available | not available | not available | not available | not available | not available |
| Assistance rate | not available | not available | not available | not available | not available | not available |

**SUS:** not available for any participant. The usual reference points (68 average, 80+ good) are not applied.

Task 2 success is not derived from the log. The protocol's "yes" also requires that the participant saw the mismatch
and read the escalation, which only the facilitator could observe.

`evaluation/user_study/sessions.csv` and `sus.csv` hold one row per planned observation with tester, mode and task
filled and every observation blank. `python -m evaluation.user_study report` refuses them, as designed, so **no
`results/user_study_*.json` exists**.

## 6. Qualitative feedback

The only participant text available is the optional note typed with a decision: 7 of 11 decisions have one [audit].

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

1. **The main measures are missing.** Until the sheets arrive, U1-U3 have no answer.
2. **One check only.** All evidence concerns one invoice with a known error. With no correct invoice in the task,
   the data cannot tell careful review from rejecting whatever is escalated.
3. **Agreement is not independent.** Participants decided after reading the agent's finding, so 11 rejections do not
   measure whether they would have found the error alone.
4. **The set-up may have changed between sessions.** In T1-T4 the summary says the code filled in the invoice and
   PO numbers "the model left out"; in T5-T6 it does not. Generation runs at temperature 0 on the same files, so a
   different model, prompt or machine is possible, but so is run-to-run variation. The cause is unknown.
5. **Three audit stores.** IDs restart at T4 and at T5, so the database was new or reset twice (T1-T3, T4, T5-T6).
   Events recorded in a store after its last export would not be visible here.
6. **Short windows.** Logged activity spans 1 to 9 minutes per participant, and the file names place the exports about
   1 to 9 minutes after the last event. The protocol plans about 30 minutes. Tasks 1, 4 and 5 leave no rows, so this
   does not show they were skipped, but the sheets should confirm which tasks each person did.
7. **Small convenience sample**, with backgrounds unknown. Six people can reveal problems; they cannot support
   population estimates.

## 8. Conclusions

The audit log verifies one part of the design with six participant codes: the agent escalated the faulty invoice
every time, gave the right differences, and left the decision to a person, and every participant rejected it. That
supports the approval gate (C13) and the escalation part of C3.

It does not complete M8. Task success, times, assistance and SUS are unknown, and the requirement "tested with 5+
users" stays **pending** in the submission check until at least five participants have all five tasks and a SUS row.

## 9. What is needed to finish

1. The recording sheets for T1-T6: background, and per task success, seconds, asked for help and a quote.
2. The ten SUS answers per participant, and the two open answers.
3. The model and prompt version per session, and what changed before T4 and before T5.
4. Whether T3 decided on the second escalation, and whether the C1 testers T1-T4 are the same people.
5. Confirmation that the consent forms were signed (keep the forms themselves out of the repository).

If a value was not written down during the session, it stays blank and is reported as missing. Times cannot be
reconstructed afterwards. A SUS form filled in later by the participant is still their own answer; its date must be
reported.

Then: `python -m evaluation.user_study report --model <model used> --prompt-version <version used>`.

## Reference

Brooke, J. (1996). SUS: a "quick and dirty" usability scale. In P. W. Jordan, B. Thomas, B. A. Weerdmeester and
I. L. McClelland (Eds.), *Usability Evaluation in Industry* (pp. 189-194). Taylor & Francis.
