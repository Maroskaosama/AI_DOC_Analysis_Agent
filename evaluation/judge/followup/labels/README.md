# Human labels behind the reported kappa (0.8936)

`rater_1.json` and `rater_2.json` are the page exports of Dec 24: 80 labels each, with the time of every label.

- **One change:** the raters' names are replaced, because this repository is public. `original_sha256` is the hash of the unchanged file and
  equals the one stored in `results/m7_followup/retrospective_agreement_seed44.json`.
- **When:** the labels were made about 42 hours after the judge ran. How they were collected, and what the files cannot prove:
  `docs/experiments/m7_followup_protocol.md`, sections 10 and 11.
- **What they reproduce alone:** the agreement between the raters (80 of 80) and how many answers each passed (48) and failed (32).
- **What is missing for the item-by-item recalculation:** the judge's stored answers (`verdicts.json`), kept in the private evidence zip. The test below
  recomputes 0.8936 from the committed counts.

```bash
pytest -q tests/test_judge_followup.py
```
