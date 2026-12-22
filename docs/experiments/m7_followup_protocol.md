# M7 follow-up study: does a stronger judge with complete evidence agree with people? (C9)

Status (Dec 22): **protocol and tools fixed; not run.** No agent answer, human label or judge verdict exists yet, and
no candidate judge was tried on any item.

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
| Sheets rejected twice, or not finished in time | "Follow-up designed, no valid κ." M7 stands alone. |

`python -m scripts.verify_submission` keeps reading C9 from the original M7 files, so it still says "not met" in every case.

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
