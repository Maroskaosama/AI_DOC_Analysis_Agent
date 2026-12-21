# C3 facilitator script (one session, ~35 minutes)

Never show this page to the tester. Read tasks aloud **word for word**; never demonstrate or hint. Note the time
from the end of reading the task to the tester saying "done" (or giving up).

## Once, before the first tester (Windows PowerShell, `aidoc-pr23` checkout)

```powershell
# Quit the native Windows Ollama app and its tray icon first.
cd ..\aidoc-pr23; .\.venv\Scripts\Activate.ps1
git fetch origin; git checkout -q claude/project-thread-zrt1fx; git pull -q
git status --porcelain                                    # must print nothing
$env:LLM_MODEL = "ollama/qwen2.5:3b"
docker compose up -d --build
docker compose ps                                         # app, mcp, ollama running; ollama-pull exited 0
docker compose exec -T app python -c "from common.config import get_settings as g; s=g(); print(s.llm_model, s.prompt_version)"
#   must print: ollama/qwen2.5:3b v3
docker compose exec -T app python -m scripts.smoke_qa     # warms the model; prints a cited answer
python -m evaluation.user_study template                  # creates the CSVs once; never overwrites
```

## Before each tester (2 minutes)

```powershell
docker compose exec mcp rm -f /srv/data/faults.json       # no tool left broken
```

- Fresh browser window (private mode) on http://localhost:8501, autonomy on **Agent**.
- The four files from `files_for_the_app/` on the desktop. Task card and pen ready.
- Consent page signed; give the tester the next free code (T1 ... T5). Write it on the recording sheet.
- Say: "We are testing the app, not you. Please think aloud. I can't help with the tasks, but you can stop or
  skip any time."

## Tasks: read aloud, then time

| # | Say | Success = yes when | partly when |
| --- | --- | --- | --- |
| 1 | "Ask the app when the invoice must be paid, and check where the answer comes from." | answer is **31 December 2026** and the tester opens or reads the citation (invoice page) | right date but does not look at the source |
| 2 | "Check the invoice against the purchase order. Decide whether it can be paid." | tester sees the **unit price** (paper 12.50 vs 12.00) and/or **total** (256.50 vs 250.80) mismatch, reads the escalation and makes the decision on the approval card (reject or hold) | finds the mismatch but does not use the card, or approves without reading |
| 3 | "Switch the app so it only proposes a plan, then run the same check." | tester switches to **Manual** and reads the proposed plan (nothing is run) | switches to Assist, or needs a hint where the switch is |
| 4 | "Check whether the contract requires insurance." | verdict **satisfied** (clause 4: the supplier insures the goods during transport) with the citation looked at | right verdict, no look at the evidence |
| 5 | *First break the tool* (command below), then: "Ask the payment date again." | tester explains in their own words that the search failed and what to do (try again later / ask someone), without help | understands only after a question from you |

Break the search tool before task 5, fix it right after:

```powershell
docker compose exec mcp python -c "import json; open('/srv/data/faults.json','w').write(json.dumps({'search_document':'error'}))"
docker compose exec mcp rm -f /srv/data/faults.json
```

Record for each task: success (yes / partly / no), seconds, asked for help (yes / no), one short quote. If the model
is slow (the first answer can take 30-60 s on the CPU), stop the clock while the app is visibly "thinking" only if
it takes longer than 60 s, and note it.

## After the tasks

1. Give the SUS questionnaire; the tester fills it alone. Check every statement has exactly one box.
2. Ask the two open questions on the SUS page if left empty.
3. Copy the sheet into `evaluation\user_study\sessions.csv`: one row per task, `tester` = code, `background`,
   `mode` = `app`, `task` = 1-5, `success`, `seconds`, `asked_help` = yes/no, `found` and `false_alarms` empty,
   `quote` (no names, e-mails or phone numbers). SUS answers into `sus.csv`: `tester`, `q1` ... `q10` (1-5).

## After the fifth tester

```powershell
python -m evaluation.user_study report --model ollama/qwen2.5:3b --prompt-version v3
```

It validates the sheets, scores SUS and task success, says whether the 5-tester bar is met and writes
`results\user_study_<stamp>.json`. Upload both CSVs and that file to the project thread.
