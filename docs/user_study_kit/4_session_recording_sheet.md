# C3 session recording sheet (facilitator, one per tester)

Tester code: ______   Background: ______________________   Date: __________   Start time: ______

Model: **ollama/qwen2.5:3b**, prompt **v3** (frozen configuration)   Autonomy at start: **Agent**

| # | Task (read aloud) | Success (yes / partly / no) | Time (s) | Asked for help? | One quote |
| --- | --- | --- | --- | --- | --- |
| 1 | "Ask the app when the invoice must be paid, and check where the answer comes from." | | | | |
| 2 | "Check the invoice against the purchase order. Decide whether it can be paid." | | | | |
| 3 | "Switch the app so it only proposes a plan, then run the same check." | | | | |
| 4 | "Check whether the contract requires insurance." | | | | |
| 5 | *(break the search tool first)* "Ask the payment date again." | | | | |

Tool fixed after task 5 (`docker compose exec mcp rm -f /srv/data/faults.json`): [ ]

Notes (problems seen, slow answers over 60 s, anything surprising):

&nbsp;

&nbsp;

&nbsp;

SUS questionnaire handed out: [ ]   Copied into `sessions.csv` / `sus.csv`: [ ]
