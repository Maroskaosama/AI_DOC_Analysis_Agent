# M7 (C9): human labels vs the LLM judge — executed; κ target not met

Status (Dec 21): **executed, target not met.** The fresh round 2 attempt (r2c) passed the acceptance check (sheet A
fails 20 of 20 known-wrong answers, sheet B 19 of 20), so it is the first valid label set. The judge (rubric v2)
reaches **κ 0.4753 against A and 0.4490 against B** (consensus 0.4673), below the 0.6 target. The two sheets agree
with each other at κ 0.963. The gap comes from the judge: it fails 17-18 answers the labellers passed and passes
none they failed (section 5c). Round 1 (κ 0.00, degenerate) and round 2 attempt 1 (rejected) stay committed as
they were. **Labeller provenance (r2c), confirmed by Maro on Dec 21:** two team members, Maroska and Marcillino,
labelled separately, with no AI assistance. No written procedure notes from the labellers were received. On that
confirmation the r2c sheets are reported as independent human labels (section 5c). The kappa target is still not met.

Automated part (samples, verdicts, provenance): `docs/experiments/m7_judge_automated.md`.

## 1. Files

| File | sha256 (first 12) | What |
| --- | --- | --- |
| `evaluation/judge/labels/ollama-qwen2.5-3b_seed42_A.csv` | `e93c20e680aa` | sheet A, as received |
| `evaluation/judge/labels/ollama-qwen2.5-3b_seed42_B.csv` | `e93c20e680aa` | sheet B, as received (byte-identical to A) |
| `results/judge_kappa_ollama-qwen2.5-3b_20261220T094610Z.json` | — | `make kappa MODEL=ollama/qwen2.5:3b JUDGE_MODEL=ollama/qwen2.5:3b` |
| `results/judge_kappa_analysis_ollama-qwen2.5-3b_seed42.json` | — | `python -m scripts.m7_kappa_analysis` (confusion matrices, constant-label check, sheet checks) |
| `evaluation/judge/prompt_v2.md` | `935648127ad4` | round 2 judge rubric (not run yet) |

Both regenerate from the committed samples, verdicts and sheets; no model call.

## 2. Sheet verification (against `samples_ollama-qwen2.5-3b_seed42.jsonl`)

- 60 rows each, same sample ids in the same order, 60 valid labels each (`pass` 60, `fail` 0), 0 notes.
- `question` and `evidence` equal, character for character, what `llm_judge sample` wrote.
- `reference` and `answer` differ in 11 rows (J003, J014, J017, J018, J023, J026, J030, J031, J032, J054,
  J055): every one is a date the spreadsheet rewrote on save, in both columns the same way (for example
  "1 November 2026" became "1-Nov-26"). Meaning is unchanged, and the labeller saw the same format in both
  columns, so the labels are not affected. The files were saved with Windows line endings (CRLF) and no BOM,
  which is consistent with Excel.
- The two files are **byte-identical** (same sha256). With constant labels, no notes and the same spreadsheet
  program, two independent labellers would also produce identical files, so this alone does not show copying;
  it also cannot show independence.

## 3. Agreement

Rows are the first rater, columns the second.

| Pair | n | pass/pass | pass/fail | fail/pass | fail/fail | Raw agreement | Expected (p_e) | Cohen's κ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| judge vs human A | 60 | 51 | 0 | 9 | 0 | 0.85 | 0.85 | **0.00** |
| judge vs human B | 60 | 51 | 0 | 9 | 0 | 0.85 | 0.85 | **0.00** |
| human A vs human B | 60 | 60 | 0 | 0 | 0 | 1.00 | 1.00 | **undefined** (0/0) |
| judge vs consensus (A = B on all 60) | 60 | 51 | 0 | 9 | 0 | 0.85 | 0.85 | 0.00 |

`llm_judge kappa` prints 1.0 for A vs B: its `cohen_kappa` returns 1.0 by convention when p_e = 1 and the raters
agree fully. Mathematically kappa is undefined there; the analysis file reports `kappa: null` and keeps the tool's
value beside it. The scoring code is unchanged.

The 9 disagreements are the 9 judge fails: 6 unanswerable items the agent answered "not found" (J004, J016, J022,
J028, J040, J045) and 3 answerable items whose value lies beyond the 300-character evidence excerpt (J041, J046,
J059). The humans passed all 9, and both deterministic references in the automated analysis agree with the
humans on all 9 (the full cited-page check passes all 60).

### Why κ = 0 here, and why it is not informative

Cohen's κ = (p_o − p_e) / (1 − p_e), where p_e is the agreement expected from each rater's own label rates.
When one rater gives the same label to every item, p_e equals that rater's agreement with anyone:

- **One constant rater (judge vs a human):** the human's pass rate is 1, so p_e = judge pass rate = p_o and
  κ = 0, whatever the judge does, as long as it fails at least one item. A judge that failed 1 item of 60 would
  also get κ = 0 (`tests/test_m7_kappa_analysis.py` checks 1, 9 and 30 fails).
- **Two constant raters (A vs B):** p_e = p_o = 1, so κ = 0/0, undefined.

Kappa measures agreement beyond chance on a two-class task. With no human "fail", there is no second class to
agree on, so the C9 question "does the judge reproduce human pass/fail decisions?" cannot be answered from this
sample. This is the kappa paradox at its extreme (high raw agreement, κ near 0 under skewed prevalence). It is also
consistent with the agent: on this sample the frozen agent is 60/60 by the deterministic page check, so a careful
labeller should mark every item pass.

Prevalence-robust statistics are listed in the analysis file only as context, **not as the C9 metric** (the
target was fixed on Cohen's κ before labelling and is not swapped afterwards): PABAK 0.70 and Gwet's AC1 0.83 for
judge vs each human.

## 4. Labelling procedure and AI assistance — to be confirmed by the team

What the files show: both sheets were filled in a spreadsheet program, all 60 rows pass, no notes, identical
bytes. What they cannot show: who labelled each sheet, whether the two labellers worked separately, whether
either saw the other's sheet or any judge output, and whether any AI tool suggested or produced labels.

Until the team writes this down (who, when, tool used, separately or not, any AI use, any rubric questions and
how they were answered), the report states only "two label sheets, both all pass" and **does not claim
independent human validation**. If any label came from an AI tool, those sheets do not count as human labels for
C9 and round 2 needs new human labellers.

Rubric clarification already visible in the labels: the written rule (`evaluation/judge/README.md`) says pass
needs the value "in the evidence shown"; the terminal tool says "the evidence supports it". In 4 rows (J041, J046, J047, J059) both sheets
say pass although the reference value is not in the evidence text the sheet shows (it is cut at 300 characters).
The agent's value is correct and is on the cited page, so the labellers either checked the documents or read
"supports" as "does not contradict". Round 2 states this rule explicitly for humans and judge alike.

## 5. Acceptance rule applied (fixed before labelling, `evaluation/judge/README.md` step 3)

Lowest judge-vs-human κ = 0.00 < 0.6, so:

1. **New rubric:** `evaluation/judge/prompt_v2.md`. Changes, each a failure class rather than an item: the
   not-found rule comes first and treats "(no answer: the assistant said it was not found)" as a pass with no
   evidence needed; date and number format equivalence is spelled out; "supported" covers an excerpt from the
   right document that is cut off before the value, as long as no excerpt shows a different value.
2. **Fresh samples, seed 43, with 20 known-wrong answers.** The seed 42 items are never used to report v2 and
   never scored with v2.
3. **Two people label the new sheets separately, by hand**, with the clarified rule (README), and record the
   procedure (section 4).
4. Judge the new samples with v2 and compute κ. Report whatever comes out.

**Known-wrong answers (team decision, Dec 20):** round 1 showed that the frozen agent's answers alone can leave
the humans with one class. Round 2 therefore replaces 20 of the 60 fresh answers, chosen with seed 43, by a wrong
value (`python -m evaluation.llm_judge perturb`, tests in `tests/test_m7_kappa_analysis.py`), labelled blind. This
measures the judge, not the agent: the mixed sample is never reported as agent accuracy, and the agent's own
seed 43 answers stay in their own file. Commands: `evaluation/judge/README.md`, round 2.

## 5b. Round 2 labelling attempt 1 (Dec 20) — verified, rejected as evidence; a fresh attempt is required

Files received Dec 20 at 10:13 UTC and committed byte-for-byte:

| File | sha256 (first 12) |
| --- | --- |
| `evaluation/judge/samples_ollama-qwen2.5-3b_seed43.jsonl` (the agent's own answers) | `925857b02cbc` |
| `evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl` (20 answers replaced) | `ee6383d8699b` |
| `evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json` (judge, rubric v2) | `230da6cef437` |
| `evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_A.csv` and `_B.csv` (rejected attempt) | `02930b7d0e09` (both) |

Check: `python -m scripts.m7_kappa_analysis --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl
--verdicts evaluation/judge/verdicts_ollama-qwen2.5-3b_seed43_mixed_v2.json --labels
evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_A.csv evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_B.csv
--page-reference --out results/m7_round2_attempt1_check_ollama-qwen2.5-3b_seed43_mixed_v2.json` (status "rejected").

Verified:

- **Provenance:** the 60 questions equal `build_questions(60, seed=43)`; 52 answered, 8 not found, 0 infrastructure
  failures, answer model `ollama/qwen2.5:3b`. The mixed file equals `perturb_samples(own answers, 20, seed=43)`
  exactly, so nothing was edited by hand.
- **Sheets:** byte-identical, 60/60 labels, all pass, 0 notes. Questions and evidence equal what the tool wrote;
  9 rows differ only by spreadsheet date reformatting, as in round 1.
- **Acceptance check (at least 18 of 20 known-wrong answers failed):** sheet A 0/20, sheet B 0/20. Both rejected.
  Both sheets also pass J009, where the agent gave no answer to an answerable question.
- **Judge (rubric v2), for the record only:** pass rate 36.7%; it fails all 20 known-wrong answers, but also 17 of
  the 39 answers that are right by the deterministic page check: all 5 correct "not found" answers (its own reasons
  call them consistent with the rule, yet it fails them), 9 values beyond the 300-character excerpt, and 3 more
  where the value is visibly in the excerpt (for example an invoice number in the first line). Against the
  deterministic reference (known-wrong = fail, else page check) its agreement is 0.72 and κ 0.48. **This is not
  the C9 number** (C9 is judge vs human labels), but it shows the 3B judge itself is unlikely to reach 0.6 with
  any valid labels.
- **The agent's own seed 43 answers:** 58/60 by the page check (J009 and J055 have no answer to an answerable
  question). Reported for context; the mixed file is never agent accuracy.
- κ judge vs each sheet is 0.00 (constant sheets again) and is not reported as a result.

What this means, independent of any kappa:

- The mixed sample contains 20 answers replaced by a wrong value by construction (`perturb`, seed 43). Under the
  written rule every one of them is a fail. A sheet that passes all 20 did not apply the rubric. Those 20 items
  act as a built-in attention check, and both sheets fail it 0/20.
- Identical bytes again, after a round where the answers differ in correctness, means the two sheets were not
  produced by two people labelling separately.
- This also weakens round 1 retroactively: there, all pass happened to match the deterministic page check, but
  round 2 shows that all pass is what these sheets give whatever the answers are. Round 1 stays committed and
  reported as it is (κ 0.00, not met), with this limitation attached.
- **C9 (judge κ ≥ 0.6 against human labels) is not satisfied, and there is no valid human label set yet.** The
  sheets are committed unchanged as a record of the attempt and are never used for a reported kappa.

**A fresh, independent labelling attempt is required**, on the same seed 43 mixed samples (the labellers have not
seen which answers were replaced, so the items stay usable):

1. Two people, labelling separately and by hand. If possible, not the same people as before. No AI tool may suggest
   or fill a label.
2. A short calibration first, on 5 round 1 items (seed 42, never reported again), so both apply the same rule.
3. New blank sheets, so the rejected ones stay as they are:
   `python -m evaluation.llm_judge sheets --samples evaluation/judge/samples_ollama-qwen2.5-3b_seed43_mixed.jsonl --attempt r2c`
4. **Acceptance check, fixed now, before any labelling:** a sheet is accepted only if it fails at least 18 of the
   20 known-wrong answers. A sheet below that is reported as rejected and is not used for kappa.
   `scripts.m7_kappa_analysis` prints the count per rater (`known_wrong_answers.failed_by`).
5. Each labeller writes a short note: name, date, time spent, tool, worked alone yes/no, AI used yes/no, questions
   about the rule.

## 5c. Round 2, attempt r2c (Dec 21) — accepted sheets; judge κ 0.449 / 0.475, target not met

Files received Dec 21 and committed byte-for-byte:

| File | sha256 (first 12) |
| --- | --- |
| `evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_A.csv` | `9c806a71cbbb` |
| `evaluation/judge/labels/ollama-qwen2.5-3b_seed43_mixed_r2c_B.csv` | `486a2abf37a7` |
| `results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2_r2c_final.json` (`scripts.m7_kappa_analysis`, run by the team on Windows) | `0e35b86da906` |
| `results/judge_kappa_ollama-qwen2.5-3b_20261221T170329Z.json` (standard `llm_judge kappa` report) | `44a1e648b49e` |

Samples and judge verdicts are the attempt 1 files above (unchanged); only the label sheets are new.

**Verified here.** Recomputing `scripts.m7_kappa_analysis` from the committed samples, verdicts and r2c sheets gives
the same numbers as the uploaded analysis file; the only differences are the Windows path separators (`\`) in its
file-name fields. The standard kappa report matches as well.

**Sheets.** 60 rows each, same ids in the same order, 60 valid labels each, 0 notes. Not byte-identical. Questions
and evidence equal what the tool wrote; 9 rows per sheet differ only by spreadsheet date reformatting ("8 December
2026" → "8-Dec-26", in reference and answer alike, 18 fields), as in earlier rounds.

| | Sheet A | Sheet B |
| --- | ---: | ---: |
| pass / fail | 39 / 21 | 40 / 20 |
| Known-wrong answers failed (acceptance: ≥ 18 of 20) | 20 / 20, accepted | 19 / 20, accepted |
| Unchanged answers failed | 1 (J009) | 1 (J009) |
| κ vs the deterministic reference (known-wrong = fail, else page check) | 1.000 | 0.963 |

J009 is an answerable question that the agent left unanswered; failing it is correct. The only A/B disagreement is
J045, a known-wrong due date (22 instead of 28 December 2026) that B passed.

**Agreement** (rows = first rater, columns = second):

| Pair | n | pass/pass | pass/fail | fail/pass | fail/fail | Raw agreement | Cohen's κ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| judge vs A | 60 | 22 | 0 | 17 | 21 | 71.67% | **0.4753** |
| judge vs B | 60 | 22 | 0 | 18 | 20 | 70.00% | **0.4490** |
| A vs B | 60 | 39 | 0 | 1 | 20 | 98.33% | 0.9630 |
| judge vs consensus (A = B, 59 items) | 59 | 22 | 0 | 17 | 20 | 71.19% | 0.4673 |

Lowest judge κ = 0.449 < 0.6: **C9 target not met.** PABAK and Gwet's AC1 (0.40-0.43 for judge vs each sheet) are
in the analysis file as context only and are not the C9 metric.

**Where the judge disagrees.** All judge/human disagreements go one way: the judge never passes an answer a sheet
failed (0 in the pass/fail cell), and it fails 17 answers both sheets passed (18 for B, adding J045). These are
the same 17 correct answers found in attempt 1: 5 correct "not found" answers, 9 values beyond the 300-character
evidence excerpt and 3 values visible in the excerpt. The judge caught all 20 known-wrong answers, so it is strict
rather than random: it rejects correct answers it cannot confirm from the excerpt. Its pass rate is 36.7% against
65-67% for the sheets.

**What the labels can and cannot support.**

- Supported: two sheets that pass a fixed, pre-registered attention check (18/20) and agree with each other and
  with the deterministic reference at κ ≥ 0.96. They are the valid label set for this round, and the κ above is
  reported as the C9 result.
- Labeller provenance, confirmed by Maro on Dec 21 (after the analysis): the two sheets were labelled by team
  members Maroska and Marcillino, separately, with no AI assistance. On that confirmation they are reported as
  independent human labels. No written procedure notes from the labellers were received (the sheets have no notes),
  so the confirmation is the team's statement, not a record in the files. It changes no number.
- Both sheets pass the same 8 answers whose reference value is not in the 300-character excerpt the sheet shows
  (J006, J011, J015, J031, J034, J040, J046, J057). The agent's values there are right by the page check, so the
  labellers either looked at the documents or read "supported" as "not contradicted". It is the same reading as in
  round 1.

**Next.** The acceptance rule from round 1 (new rubric, fresh samples) has been used once already. Another judge
round would mean a third rubric tuned on the same failure classes, so the result stays as reported: executed,
κ 0.449-0.475, not met. The likely fix is outside the frozen configuration (a longer evidence excerpt or a larger
judge model) and is named as future work only.

*Added Dec 22:* that future work is a separate study with its own protocol, `docs/experiments/m7_followup_protocol.md`
(run Dec 22, computed κ 0.8936, label provenance not confirmed). It changes nothing above.

## 6. Limitations

- One judge model, the same 3B model as the answerer; 60 items; DEV documents; Q&A only.
- The 300-character evidence clip (`graph.report`, frozen) limits what both judge and humans see.
- No adjudication round; consensus = items where A and B agree (all 60 here).
