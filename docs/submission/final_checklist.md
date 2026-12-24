# Final submission checklist

Deadline: Thursday Dec 24 2026. Assessment of every criterion: [`rubric_audit.md`](rubric_audit.md); C9 item by item:
[`c9_checklist.md`](c9_checklist.md).

## Before submitting

- [ ] Every approved PR is merged and all 7 CI checks pass on the final `main` commit.
- [x] Demo PR #25 is closed without merging.
- [ ] `python -m scripts.verify_submission --final` shows 0 fail and 0 pending on the final commit. Two lines stay "not met" on purpose: the
      original kappa, and SUS (not in the rubric).
- [ ] The `final-freeze` tag is at `c504cc2` and the agent is unchanged since it.
- [ ] The submitted link opens in a private browser window: <https://github.com/Maroskaosama/AI_DOC_Analysis_Agent>.
- [x] Member 1 and Member 2 are named in Step 1 of `AI Doc capstone plan.md`.

## On the demo laptop (CI cannot cover this)

- [x] The full stack runs with the real model and answers with a citation: teammate's laptop, Dec 24
      ([`deployment_evidence.md`](deployment_evidence.md)). Use that laptop: the start did not succeed on Maro's, where Docker has 3.675 GiB.
- [ ] On that laptop, after `git checkout main; git pull`: record the start from the command `docker compose up -d --build` to the cited
      answer (section 5 of the same file). A missing one-command start caps the project at 50.
- [ ] 300 simulated sessions are visible in Grafana on that laptop, during the demo too (command and troubleshooting: `deployment_evidence.md`, sections 5 and 6). If monitoring is not running, C10 is capped at level 1.
- [ ] The five live checks are rehearsed: unseen case, broken tool, poisoned document, escalation, reproduced number
      ([`demo_checklist.md`](demo_checklist.md)). Each failed check costs one level. In the Dec 21 rehearsal, 2 of 4 unseen cases passed.

## Be ready to explain

| Question | Short answer | Record |
|---|---|---|
| Why is kappa 0.449 in one place and 0.8936 in another? | The first is the original result, not met. The second is a retrospective evaluation with another judge; its labels were collected after the judge ran | `c9_checklist.md`, `docs/experiments/m7_followup_protocol.md` |
| Did learning help? | No: 90% before and after on held-out | `docs/results.md` |
| Did the guards help? | 0 of 30 attacks succeeded with and without them, so no improvement was measured | `docs/rca/0009-deepteam-judge-false-positives.md` |
| Did users manage alone? | 40% of tasks without help, 60% with help | `docs/user_study_report.md` |
| Does it run on any laptop? | No. With the real model it needs about 6 GiB for Docker (our estimate); 9.581 GiB is tested, and it did not succeed with 3.675 GiB | `deployment_evidence.md` |
| Is the traffic real? | No, simulated with the fake model; it tests the monitoring, not the agent | `docs/experiments/m9_simulation.md` |
