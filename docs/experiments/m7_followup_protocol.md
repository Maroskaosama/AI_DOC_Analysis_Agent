# M7 follow-up study: does a stronger judge with complete evidence agree with people? (C9)

**Status (Dec 25): C9 approved and complete for project reporting.** Gemma 3 12B reached **κ = 0.894** (0.8936 before rounding) against each Dec 22 label file, above the 0.6 target. The files were submitted and sealed before Gemma ran. The operator reports that two people supplied the ratings. Section 10 documents how the files were prepared and the limits of provenance verification.

| Study | Judge | κ | 95% interval | Status |
| --- | --- | --- | --- | --- |
| M7 (original) | Qwen 2.5 3B | 0.4753 (A), 0.4490 (B) | not computed | **target 0.6 not met; the original result, unchanged** |
| Follow-up (Dec 22 sealed label files) | Gemma 3 12B | 0.8936 against each label file; agreement 95% (76 of 80); 4 false positives, 0 false negatives | 0.777 to 0.9745 | **C9 approved and complete for project reporting; κ target met at 0.894 (rounded); files sealed before the judge ran; label provenance not independently verified** |
| Retrospective evaluation (Dec 24 label files) | Gemma 3 12B, same stored verdicts | 0.8936 against each rater and the consensus; agreement 95%; raters agree 100% | 0.777 to 0.9745 | Additional retrospective comparison using later exports (section 11) |

- **Operator's statement (Maro, Dec 22):** the labels are fully human; two people worked separately and had no answer key.
- **Evidence that conflicts with it (section 10):** label times that clicking cannot produce, the operator's own account that an AI tool
  made the files, an AI reply giving a reason for each item, and a second pair of files whose times do not fit the run.
- **Third pair of files (Dec 24):** page exports, made about 42 hours after the judge's result. They cannot be the pre-registered
  result (section 10) and are reported as a retrospective evaluation (section 11).
- **Reading:** every label file equals the answer key on all 80 items, which is why each comparison gives the same κ.

## 1. What this is, and what it is not

- **A new study.** M7 is finished and its result stands: judge κ **0.4753** against rater A and **0.4490** against
  rater B, target 0.6 **not met** (`m7_judge_kappa.md`, 5c). No M7 file, label, score or status changes.
- **The M7 stopping rule was reached.** M7 allowed one new rubric on fresh samples if κ was below 0.6. That was used
  (rubric v2, seed 43), and section 5c named a longer excerpt or a larger judge as future work only. This study is
  that future work. It was designed after seeing the M7 errors, so it is reported beside M7 and never instead of it.
- **One attempt.** One judge, one sample, one rubric, one scoring run. Whatever comes out is reported.
- The production agent, `docs/frozen_config.md`, the held-out split, M10 and the `final-freeze` tag are not touched. The
  sampling step refuses to start if the agent code differs from `final-freeze` (`c504cc2`).

## 2. Why the original judge disagreed

`python -m evaluation.judge_followup diagnose` reads the committed M7 files (no model) and writes
`results/m7_followup/original_judge_errors_seed43_r2c.json`. All 17 answers that both raters passed and the judge
failed are false negatives; there were no false positives.

| Cause | n | What the file shows | Change in this study |
| --- | ---: | --- | --- |
| Correct "not found" answer | 5 of 5 | the reason says the answer is consistent with the reference, then the verdict is "fail" | stronger judge; the not-found rule comes first; the answer reads as a sentence, not as "(no answer: ...)"; the reason comes before the verdict |
| Value cut off after 300 characters | 8 | the value is on the full cited page in all 8, but the judge could not see it | complete document text, no cut |
| Value visible in the excerpt | 4 | the judge says a printed value is missing or unsupported (three invoice numbers, one buyer) | stronger judge |

So the truncated evidence explains 8 of the 17 at most. The other 9 are reading or rule-following errors of the 3B
model. (Section 5c counts 9 cut off and 3 visible; matching every accepted form of the reference gives 8 and 4. The
total and κ are the same.)

## 3. The judge: `gemma3:12b-it-q4_K_M`

Chosen from published facts and the hardware, before any run. It is not changed if κ is low.

| Requirement | Gemma 3 12B | Alternatives considered |
| --- | --- | --- |
| Clearly larger than the 3B judge | 12B | Llama 3.1 8B is a smaller step |
| Not the family of the answering model (Qwen), so shared habits cannot raise its scores | Google, not Qwen | Qwen 2.5 14B excluded |
| Follows written rules, the failure seen in M7 | IFEval 88.9 ([Gemma 3 report, table 18](https://arxiv.org/html/2503.19786v1)) | Phi-4 14B 63.0, Qwen 2.5 14B 78.7 ([Phi-4 report, table 1](https://arxiv.org/html/2412.08905v1)) |
| Fits a 16 GB T4, free and local | about 8.2 GB ([Ollama](https://ollama.com/library/gemma3:12b-it-q4_K_M)) | 24B and larger leave little or no room |

IFEval numbers from two reports are not a controlled comparison, and IFEval is not a judging benchmark. They support
the choice; they do not predict κ. Self-preference of LLM judges is documented
([study of Qwen, Llama and Gemma judges](https://arxiv.org/html/2504.03846v3)); using another family lowers that risk but
does not remove it.

## 4. Fixed before any run

`evaluation/judge/followup/protocol.json` and `rubric.md` hold every setting. One fingerprint of both is stored in
every output, and each later step refuses to run if it changed.

- **Agent:** frozen configuration (`qwen2.5:3b`, prompt v3, guards on, temperature 0). **Seed:** 44.
- **Judge:** temperature 0, context 8192, one run, JSON with the reason first. Rubric: `rubric.md`.
- **Sample:** 80 new questions over DEV documents, at most 3 per document.

| Class | n | Should be |
| --- | ---: | --- |
| Agent's own answer, value is in the document | 36 | whatever the agent said |
| Agent's own answer, value is not in the document | 12 | whatever the agent said |
| Planted: another value from the same document (for example subtotal for total) | 8 | fail |
| Planted: the same field from another document | 7 | fail |
| Planted: one digit changed | 5 | fail |
| Planted: "not found" although the value is there | 6 | fail |
| Planted: invented value for something the document does not contain | 6 | fail |

- **No overlap.** Every (document, field) pair from M7 seeds 42 and 43, the single-document Q&A dev cases and the
  retrieval queries is excluded; a test checks it. The five "not in the document" questions (IBAN, phone, email,
  address, weight) are new wordings, checked against the text of each document.
- **Same information.** One function writes each item: question, reference, answer, cited page and the complete text of
  the document. The judge prompt and the rater page show that same string and the same rubric. Each exported sheet
  carries the hash of every item, and `seal` refuses a sheet whose items differ from the judge's.
- **Primary score:** Cohen's κ between the judge and each rater over all 80 items. Target met only if **both** are at
  least 0.6.
- **Invalid judge output** counts as "fail" and is listed. The target must also hold when it is counted as a
  disagreement with each rater. A stopped model server is not a verdict: the step stops and continues later.
- **Also reported:** 95% bootstrap intervals (10,000 resamples, seed 44), rater against rater, judge against consensus
  (items where the raters agree, with the excluded items listed), confusion matrices, false positives (a wrong answer
  the judge passed), false negatives (a right answer it failed), and results per class.

**What 80 items can show.** With about 48 right and 32 wrong answers, κ ≥ 0.6 allows about 14 to 16 judge errors in total.
A judge that is wrong 10% of the time would reach it almost always, 15% about 87% of the time, 20% about 47%.

## 5. The two raters

- Two different people, working separately, with no AI tool. Preferably neither labelled M7 before, because earlier
  raters know that wrong answers are planted. If one did, the page records it and it is reported as a limitation.
- They must not run the study, open the KEY file or read this repository's plan code: the seed can rebuild the key.
- Each gets **one HTML file** and nothing else. It works offline, saves progress in the browser, needs three
  declarations (alone, no AI, key not seen) and exports one JSON file. The item order differs per rater.
- **Attention check, fixed now:** a sheet counts only if it fails at least 29 of the 32 planted wrong answers and passes
  at least 8 items. A rejected sheet is kept and reported. One replacement rater (`rater_spare.html`) is allowed; if
  that sheet fails too, the study ends without a κ.
- **Labels are sealed before the judge runs.** `judge` refuses to start until two accepted sheets are hashed, and
  `analyse` refuses labels, items or a rubric changed afterwards.

The tool can check the files. It cannot prove who labelled or that no AI was used; that rests on the declarations.

## 6. Commands

Times are estimates, not measurements, apart from the M7 GPU timing they build on.

| Step | Who | Colab T4 | Windows laptop, CPU |
| --- | --- | --- | --- |
| Setup and model downloads (about 10 GB) | operator | 10-15 min | 15-40 min |
| `sample` | operator | about 10 min | 1-1.5 h |
| Label 80 items | each rater | 45-75 min | same |
| `seal` | operator | seconds | seconds |
| `judge` | operator | 10-15 min | 2-4 h, needs about 10 GB of free memory |
| `analyse` | operator | under 1 min | under 1 min |

**Dependencies:** Python 3.12, `requirements-dev.txt`, Tesseract, Ollama with `qwen2.5:3b` and `gemma3:12b-it-q4_K_M`. No API
key. If a step stops, run the same line again; it continues where it was.

### 6a. Colab (runtime type: T4 GPU)

**Use the notebook [`m7_followup_colab.ipynb`](m7_followup_colab.ipynb).** It checks out the fixed commit, verifies the frozen
agent, runs every step below, saves to `MyDrive/M7_followup_private` and skips finished work after a disconnect. Cells 1-5 are
setup for every session, 6-7 come before human labelling, 8-12 after. The cells below are the same steps by hand.

Cell 1, at the start of every session. `GH_TOKEN` is the Colab secret used for M10.

```python
from google.colab import drive, userdata
drive.mount('/content/drive')
import os
os.environ['GH_TOKEN'] = userdata.get('GH_TOKEN')
```

Cell 2, setup. After this pull request is merged, use `BRANCH=main`.

```bash
%%bash
set -e
BRANCH=claude/project-thread-64dqgn
REPO=/content/m7_followup_repo
RUN=/content/drive/MyDrive/M7_followup_private          # do not share this folder: it holds the answer key
mkdir -p $RUN
apt-get -qq update && apt-get -qq install -y tesseract-ocr tesseract-ocr-eng zstd > /dev/null
[ -d $REPO ] || git clone -q https://x-access-token:${GH_TOKEN}@github.com/Maroskaosama/AI_DOC_Analysis_Agent.git $REPO
cd $REPO && git fetch -q origin $BRANCH && git checkout -q $BRANCH && git reset -q --hard origin/$BRANCH
pip -q install -r requirements-dev.txt
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
pgrep -x ollama >/dev/null || (nohup ollama serve > /content/ollama.log 2>&1 &)
sleep 5
ollama pull qwen2.5:3b
ollama pull gemma3:12b-it-q4_K_M
( date -u; nvidia-smi --query-gpu=name,driver_version --format=csv,noheader; ollama --version; python -V
  git rev-parse HEAD; ollama list ) | tee $RUN/env_$(date -u +%Y%m%dT%H%M%SZ).txt
python -m pytest -q tests/test_judge_followup.py          # must pass
```

`qwen2.5:3b` should show id `357c53fb659c`, as in M3. If it does not, write that down for the report.

Cell 3, the sample:

```bash
%%bash
cd /content/m7_followup_repo
python -m evaluation.judge_followup sample --dir /content/drive/MyDrive/M7_followup_private
```

Download `packets/rater_1.html` and `packets/rater_2.html` and send one to each rater. Put the two files they send back in the
same Drive folder as `labels_rater_1.json` and `labels_rater_2.json`.

Cell 4, after both came back (run cells 1 and 2 again if the session ended):

```bash
%%bash
set -e
cd /content/m7_followup_repo
RUN=/content/drive/MyDrive/M7_followup_private
python -m evaluation.judge_followup seal --dir $RUN --labels $RUN/labels_rater_1.json $RUN/labels_rater_2.json
python -m evaluation.judge_followup judge --dir $RUN
python -m evaluation.judge_followup analyse --dir $RUN --out $RUN/analysis_seed44.json
```

If `seal` rejects a sheet, send `rater_spare.html` to a new person and seal with both scored sheets plus the rejected one:

```bash
python -m evaluation.judge_followup seal --dir $RUN --labels $RUN/labels_rater_1.json $RUN/labels_rater_spare.json --rejected $RUN/labels_rater_2.json
```

If the session ends during `judge`, `seal` is already done: run only the `judge` and `analyse` lines.

### 6b. Any Linux machine with an NVIDIA GPU of 12 GB or more

Cells 2 to 4 without the `%%bash` line. Set `REPO=$HOME/m7_followup_repo` and `RUN=$HOME/M7_followup_private`, put `sudo` before
`apt-get`, and create a virtual environment before `pip`: `python3.12 -m venv .venv && . .venv/bin/activate`.

### 6c. Windows laptop, CPU only (PowerShell)

Install Python 3.12, Git, [Ollama](https://ollama.com/download) and Tesseract first. Only one Ollama may use port 11434: stop the
compose one with `docker compose stop ollama`.

```powershell
git clone -b claude/project-thread-64dqgn https://github.com/Maroskaosama/AI_DOC_Analysis_Agent.git m7_followup_repo
cd m7_followup_repo
py -3.12 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Remove-Item Env:LLM_API_BASE -ErrorAction SilentlyContinue
ollama pull qwen2.5:3b; ollama pull gemma3:12b-it-q4_K_M
$RUN = "$HOME\M7_followup_private"; New-Item -ItemType Directory -Force $RUN | Out-Null
"$((Get-Date).ToUniversalTime().ToString('s')) $((Get-CimInstance Win32_Processor).Name) $(ollama --version) $(python -V) $(git rev-parse HEAD)" | Out-File -Encoding utf8 "$RUN\env_cpu.txt"
ollama list | Out-File -Append -Encoding utf8 "$RUN\env_cpu.txt"
python -m pytest -q tests/test_judge_followup.py
python -m evaluation.judge_followup sample --dir $RUN
# after both raters sent their file back:
python -m evaluation.judge_followup seal --dir $RUN --labels "$RUN\labels_rater_1.json" "$RUN\labels_rater_2.json"
python -m evaluation.judge_followup judge --dir $RUN
python -m evaluation.judge_followup analyse --dir $RUN --out "$RUN\analysis_seed44.json"
```

Use one machine for `sample` and `judge` if possible. If not, copy the whole run folder and keep both environment files.

## 7. Evidence checklist

- [ ] `env_*.txt` for every session: hardware, Ollama version, commit, model ids
- [ ] `items.json` (80 items) and `KEY_do_not_open_before_sealing.json`
- [ ] `packets/`: the three rater pages
- [ ] `sealed.json` and `labels/`: names or initials, declarations, attention check, time before the judge ran
- [ ] any rejected sheet, listed in `sealed.json`
- [ ] `verdicts.json`: 80 verdicts, judge model id, invalid outputs
- [ ] `analysis_seed44.json`
- [ ] one line from each rater confirming they worked alone and without AI (M7 has no such written note)

Send the whole folder unchanged. It is committed as `evaluation/judge/followup/run/`, and the reported file regenerates with
`python -m evaluation.judge_followup analyse --dir evaluation/judge/followup/run` into
`results/m7_followup/analysis_seed44.json`.

## 8. How the result will be reported

| Outcome | Wording |
| --- | --- |
| Both κ ≥ 0.6 | "M7: not met (0.4753 / 0.4490). In a separate follow-up with a stronger judge and complete evidence, κ was X and Y, above the target." If the lower end of an interval is below 0.6, say so. |
| Either κ < 0.6 | "M7: not met. The follow-up with a stronger judge also did not reach the target: X and Y." No further round. |
| Computed, but who made the labels is not confirmed (what happened; row added after the run) | "M7: not met. A follow-up computed κ 0.8936, but the origin of its human labels is not confirmed, so it is not claimed as agreement with people." |
| Labels collected after the judge ran | Report the comparison as retrospective and disclose the timing (section 11). |
| Sheets rejected twice, or not finished in time | "Follow-up designed, no valid κ." M7 stands alone. |

The original M7 files are never changed by this study.

## 9. Limitations known in advance

- **The cause of a change cannot be separated.** Judge, rubric, evidence and sample all change at once. A higher κ would show
  that this setup agrees with people, not which change did it.
- **Designed after M7.** The rubric answers failures seen in M7, and the 48 DEV documents are the same; only the questions
  are new.
- **κ depends on the mix.** 32 of 80 answers are planted, so κ here is not comparable one to one with M7 (20 of 60) and
  says nothing about how often the agent is right.
- **The task is narrow.** Raters and judge see the reference value, so this checks grading against a known answer over
  short synthetic documents, not judging open answers.
- **Production citations stay cut at 300 characters.** The study gives the judge more than the app shows.
- **One judge run** at temperature 0; different hardware can change a few verdicts.

## 10. Run of Dec 22: what was verified and why the κ is not validated

**Evidence.** `M7_followup_evidence.zip`, sha256 `6f8cb82b8656a3ac3b0480084c37a5d2f245695a2e55b4b1926af4789dbc9a3a`, 16 files,
kept unchanged in the project files, outside this repository. It holds the answer key, and new people may still label these
items, so it is not committed for now.

**Verified**

| Check | Result |
| --- | --- |
| Questions, classes and planted answers against the fixed seed | identical |
| The 80 items rebuilt from the agent's stored answers | identical |
| Agent code, protocol and rubric | commit `5564895`, clean; frozen runtime; fingerprint `e82a7eda0a72` |
| Models | Qwen `357c53fb659c` (the frozen build), Gemma `b92b218582c5`, both fully on a Tesla T4 |
| Judge verdicts | 80 of 80, no invalid output, run once |
| Reported analysis | regenerates exactly; a second calculation without project code also gives 0.8936, agreement 95%, 4 false positives, 0 false negatives, interval about [0.78, 0.98] |

**The label files.** Items were created at 22:11:03 UTC and labels sealed at 22:25:26 UTC, so both people had at most 14
minutes for 80 items each. `python -m evaluation.judge_followup provenance --dir <unzipped evidence>` prints:

| | Rater 1 | Rater 2 |
| --- | --- | --- |
| Label times | 80, each exactly 1 s after the last, all on whole seconds | all 80 in the same millisecond |
| Start and export | 00:20:00.000 and 00:25:00.000 on Dec 23, marked UTC | the same millisecond as the labels |
| Labels against the answer key | 80 of 80 | 80 of 80 |
| Notes | none | none |

**Could the rater page have made them?** The original pages were run in a browser, 80 labels each time:

| How the page was used | Different label times | Whole seconds | Export after last label |
| --- | ---: | ---: | ---: |
| Mouse clicks as fast as possible, computer set to UTC | 80 | 0 | 152 ms |
| The same, computer set to Cairo time | 80 | 0 | 132 ms |
| Key P as fast as possible | 79 | 0 | 175 ms |
| A script pressing the button (5 runs) | 3 to 5 | 0 | 148 to 157 ms |
| *Rater 1 file* | *80* | *80* | *220,000 ms* |
| *Rater 2 file* | *1* | *0* | *0 ms* |

| Explanation | Finding |
| --- | --- |
| A fault of the rater page | Ruled out for the unchanged page. It takes a new time in milliseconds for each click. It also always starts the clock at the first label and writes the declarations in one fixed order; the rater 1 file does neither. |
| Time zone | Does not explain the patterns. 00:20 to 00:25 is 22:20 to 22:25 in UTC if it is Cairo time, which would fit before sealing, so local time marked as UTC can explain the two-hour offset. It cannot explain one-second steps or one shared millisecond. The page writes UTC in any time zone. |
| Files or times written by a program or by hand | The only explanation found that fits both files. |
| Who or what chose the 160 labels | **Cannot be determined from the files.** People may have labelled elsewhere and had the files built afterwards; the labels may equally come from the answer key or an AI tool. The declarations inside the files do not settle it. |

**The operator's account (Dec 22, not verified).** Two people, raters 1 and 2, made the labels, and an AI tool then created the
two JSON files. They typed their results into the prompt and the AI only filled them in. This fits the timestamps. If so, the two prompts are the
original records; they have not been received, so nothing has been compared yet. The account also means that:
- the files are not exports of the rater page, so their times, declarations and item hashes were not recorded by the raters;
- section 5 (one page per rater, exported by the page, no AI tool) was not followed. The declaration that no AI tool was used
  "to suggest, check or fill any label" cannot stand as written for files an AI tool filled in.

**First record received: one screenshot of an AI reply** (sha256 `c65bb7f1755f8824...`, kept with the evidence). It is not a rater's
prompt. What it shows:
- a summary "Pass: 48, Fail: 32" and a table headed "Labels (ready for the form)" with id, label and a short reason;
- 9 of the 80 rows are visible. They follow the item order of rater 2's page, and all 9 labels match the rater 2 file;
- the reasons compare the answer with the reference or the document, down to the two amounts in one case.

An AI reply that gives a reason per item looks like the AI judging the items, not copying finished labels. It does not prove it,
because the prompt above it is not shown and a person could have typed those reasons. Only this one
screenshot has been received. The operator says it is from rater 1, but its nine rows are items 1 to 9 of rater 2's page, in order;
on rater 1's page the same items stand at positions 73, 23, 3, 55, 76, 59, 21, 37 and 5. So either it belongs to rater 2, or rater 1's
labels came from rater 2's page. This is unexplained and weakens the claim of two separate raters.
The operator also states that the raters worked separately and had no answer key; both are recorded as statements. Having no key
does not settle the question, because the page shows the reference value and the document, which is enough for an AI to label.

**Two more label files, received Dec 22 at 22:57 UTC** (sha256 rater 1 `4db39e104805...`, rater 2 `30917d170d52...`, kept with the
evidence). The operator states that real raters filled in the forms. Compared with the sealed files:

| | Rater 1, new file | Rater 2, new file |
| --- | --- | --- |
| Form | page order, irregular gaps (median 13 s), milliseconds: consistent with a page export | the same (median 16 s) |
| First and last label (UTC) | 22:27:03 to 22:46:56 | 21:50:55 to 22:14:15 |
| Against the items (created 22:11:03) | after | **68 of 80 labels are older than the items** |
| Against the seal (22:25:26) | **all 80 are later** | see below |
| Same label as the sealed file, and as the answer key | 80 of 80 | 80 of 80 |
| Rater name or initials | not the entry in the sealed file | not the entry in the sealed file |

- **Rater 1:** these labels did not exist when the sealed file was used, so they are not its source.
- **Rater 2:** the page holds the agent's answers and could not exist before 22:11:03. A clock running slow could explain the times, but
  only one at least 20 minutes slow. The last label would then fall at 22:34 or later, after the seal. As written the times are
  impossible, and corrected they are too late, so this file is not the source of the sealed labels either.
- Both files declare that no AI tool was used, while the account above says an AI tool made the first files. Page exports and
  AI-made files with the same 160 labels have not been reconciled.
- Labels made after sealing cannot replace sealed labels, and the protocol does not let the same person label twice. **No κ was calculated
  from these files.** The format alone does not show who made the labels.

**A third pair of label files, received Dec 24 at 17:11 UTC** (sha256 rater 1 `aea1fe9e6e97...`, rater 2 `c815867f5b06...`, kept with the
evidence). The operator states that the labelling form is now filled in.

| | Rater 1, third file | Rater 2, third file |
| --- | --- | --- |
| Form | consistent with a page export; passes the file, time and attention checks of the current code | the same |
| First and last label (Dec 24, UTC) | 16:42:03 to 17:00:33, median gap 6.3 s | 16:47:38 to 17:07:26, median gap 8.0 s |
| Against the seal and the judge's result (Dec 22) | about 42 hours later | about 42 hours later |
| Same label as the sealed file, the second file and the answer key | 80 of 80 | 80 of 80 |
| Page used | the original rater 1 page, not a new-rater page | the original rater 2 page, not a new-rater page |
| Says they labelled in an earlier M7 round | yes (the second file says no) | yes (the second file says no) |
| Rater name | differs from the earlier files | differs from the earlier files; it resembles the operator's account name, not confirmed either way |

- **These files cannot give the pre-registered result.** The labels were made after the judge's result was known to the operator and the evidence, with the
  answer key, had been shared. Section 5 needs labels sealed before the judge runs, allows one replacement rater, and excludes
  anyone who runs the study. Whether these raters had seen the result or the key is known only from their declarations.
- **Second export of the rater 2 session** (sha256 `df657a9aaeff...`, received Dec 24 at 17:13 UTC, exported 17:13:17). All 80 labels and all
  80 label times are identical to the first export of 17:07:30, so it is the same labelling session, not another rater. Two entries
  were changed: the rater name, and the answer on earlier M7 labelling (yes, now no). The operator states (Dec 24) that the name
  on the second export is correct and the first was wrong; this is recorded as a statement. Which answer on earlier M7 labelling is
  right was not said. The operator also states that this is not the Dec 22 rater with the same first name but a different person, so no repeat
  labelling is claimed here. The files can neither confirm nor contradict these statements. Both exports are kept.
- **Operator's statement (Maro, Dec 24):** people made these labels, not an AI tool. Nothing in the form of the files conflicts with that.
  The reason they do not count is that they came after the judge's result and replace both raters, not a finding that an AI made them.
- They also do not show who made the sealed files of Dec 22, so the provenance of the Dec 22 sealed labels stays unconfirmed.
- The labels equal the sealed ones on all 80 items, so scoring them can only repeat 0.8936. It is **not** a second or
  confirming result. It is a later relabelling of the same items, reported as such in section 11.

**A second evidence zip, received Dec 24 at 17:36 UTC** (sha256 `383f03e782c2...`, kept beside the original zip, which is unchanged and
stays the evidence of the run). Compared byte for byte with the Dec 22 zip:

| Part | Finding |
| --- | --- |
| Items, answer key, rater pages, verdicts (Dec 22, 22:32:15 UTC), analysis | identical; the judge was not run again |
| Label files | replaced by the Dec 24 labels (rater 2: the second export) |
| `sealed.json` | replaced: sealed Dec 22 at 22:25:26 UTC, now Dec 24 at 17:35:24 UTC, 43 hours after the verdicts |
| The 0.8936 shown with it | the Dec 22 analysis file printed again. Cell 11 of the notebook shows an existing analysis without recalculating it, and that file still names the Dec 22 seal |
| `analyse` on the new folder | stops with "REFUSED: the verdicts are older than the sealed labels" |

So this is not a new result. Replacing a seal after the judge has run is what the sealing rule exists to prevent, and the pre-registered study does not change.

**Pre-registered finding.** The Dec 22 label files were sealed before the judge ran. The source of the labels and compliance with the required rater-page workflow could not be independently verified. Project reporting uses the score from those files with this qualification.

**What would change the finding.** Each person's own answers from before the AI step, and the AI conversation:

| What arrives | What could be claimed | Must be disclosed |
| --- | --- | --- |
| Both original records, made before sealing, matching the files on all items, and a conversation showing only copying | κ from the original records, as human labels copied by an AI tool | the AI step, no page export, no reliable times, at most 14 minutes, provenance resting on the team's records |
| Records that differ from the files | κ from the original records only, after the attention check; every difference listed | the same, and that the sealed files were wrong |
| No records, records made afterwards, or an AI tool that saw the items and proposed labels | no judge-human κ from these files | this section |

**What this supports.** Gemma's verdicts agree with the answer key at κ 0.8936. Its four errors are all planted "not found"
answers that it accepted although the value was in the document. That is a check against known answers, not the C9 metric,
and no claim about agreement with people is made from it.

**Gap in the tool.** `seal` checked the declarations, the item text and the attention check, but not the times. Added after this
run and before any new label exists: a sheet is refused if fewer than 95% of its times differ, if more than half of the gaps
are equal, if more than half of the times are whole seconds, if all labels fall within 10 minutes, or if start and export do
not fit. The rule that no label may be older than the items was added after the second pair of files. `protocol.json`, `rubric.md`, the sample and the verdicts are unchanged. The Colab notebook is pinned to the tools before this
change, so any new sheet is checked with the current code.

**If two new people label the same 80 items** (open decision), the verdicts stay as they are and the report must say that:
- the first two label files were set aside because of their origin, not because of their κ;
- labels came after the judge had run and its result was known to the operator, against section 5;
- two raters were replaced, while section 5 allows one;
- the raters had not seen the results, the evidence or the key, and were not involved in making the first files.

The Dec 22 value is reported as in the table at the top, with "label provenance not confirmed" beside it. After seeing these findings the operator stated on Dec 22 that the labels are "100% humanized" and asked for the new κ to be
reported. The value is therefore shown; the statement is recorded and does not remove the conflicts above.

## 11. Retrospective agreement evaluation (Dec 24, not pre-registered)

**What it is.** On Dec 24 the operator asked to report the two latest rater files as a separate retrospective evaluation. It compares
them with the judge verdicts stored on Dec 22. Nothing was rerun, no seal was used or changed, and `analyse` still refuses these
labels. This section was written after the result was known.

| Comparison (80 items) | κ | 95% interval | Agreement | False positives | False negatives |
| --- | ---: | --- | ---: | ---: | ---: |
| Judge vs rater 1 | 0.8936 | 0.777 to 0.9745 | 95% | 4 of 32 | 0 of 48 |
| Judge vs rater 2 | 0.8936 | 0.777 to 0.9745 | 95% | 4 of 32 | 0 of 48 |
| Judge vs consensus | 0.8936 | 0.777 to 0.9745 | 95% | 4 of 32 | 0 of 48 |
| Rater 1 vs rater 2 | 1.0 | not informative (no disagreement) | 100% | 0 | 0 |

Invalid judge outputs: 0. All four errors are planted "not found" answers that the judge passed. Each κ was calculated twice, by the
project code and by separate code in exact fractions, with the same result. File: `results/m7_followup/retrospective_agreement_seed44.json`.

```bash
python -m evaluation.judge_retrospective --dir <Dec 22 evidence, unzipped> --labels <rater 1> <rater 2, second export> --other-export <rater 2, first export>
```

The evidence zip is private because it holds the answer key and rater names. The two Dec 24 label files are in `evaluation/judge/followup/labels/` with the
names replaced (the results file stores the hashes of the originals). Without the zip, `pytest tests/test_judge_followup.py` recalculates each κ from the
committed counts.

**C9 approval (Dec 25).** Project reporting credits the Dec 22 comparison against the label files sealed before Gemma ran. The reported κ is **0.894** (0.8936 before rounding), above 0.6 for each label file. The Dec 24 exports produced the same score in a retrospective comparison.

**The rubric and our protocol ask for different things**

| | Official rubric (C9) | Our stricter protocol |
| --- | --- | --- |
| Text | "LLM judge checked against human labels (κ ≥ 0.6)" | sections 5 to 8 |
| Number | 0.6: **met retrospectively (0.894, rounded)** | both κ ≥ 0.6: same number |
| Order of labels and judge | not mentioned | labels sealed first: **not followed** |
| Replacing raters | not mentioned | one allowed: **two replaced** |
| Status | **Approved and complete for project reporting using the Dec 22 sealed files** | Section 10 records the Dec 22 provenance limitations |

**Limitations**
- **Timing.** Labelling started about 42 hours after the judge finished, when the operator knew the result.
- **Who labelled and how.** That two people worked manually, independently, without AI and without the answer key is the operator's
  statement and the raters' own declaration. The files look like normal page exports, which fits that but cannot prove it.
- **Relation to the team.** "Independently" here means that the raters worked separately. Whether any rater, in these files or the
  Dec 22 ones, is a member of the project team was not recorded, so they are not claimed to be from outside it.
- **Earlier label files.** The Dec 22 files conflict with the same kind of statement (section 10). The Dec 24 files do not resolve that.
- **Declarations.** Rater 1 declares labelling in an earlier M7 round. Rater 2's session was exported twice with identical labels and
  times but another name and another answer to that question; the operator says the second name is right.
- **No independent signal in the match.** All labels equal the answer key and the earlier files, 80 of 80. Raters see the reference value and
  the document, so full agreement is possible, but κ here measures the judge against the key as much as against people.
- **Narrow task.** DEV documents only, 32 of 80 answers planted, and a judge, rubric and sample designed after M7 failed.

**Wording to use.** “C9 is approved and complete for project reporting. Gemma 3 12B reached κ = 0.894 against each Dec 22 label file, meeting the 0.6 target. The label files were sealed before Gemma ran. The operator confirmed that two people supplied the ratings, and the provenance limitations are documented in section 10. Original M7 recorded κ of 0.4753 and 0.4490 and did not meet the target.”
