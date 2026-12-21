Decide whether the document excerpts below satisfy the requirement.

REQUIREMENT: {requirement}

EXCERPTS:
{evidence}

Answer with one status:
- "satisfied": an excerpt clearly shows the requirement is met
- "not_satisfied": an excerpt clearly shows it is not met
- "unclear": the excerpts do not settle it

Return JSON only, with these keys:
- "status": one of the three values above
- "evidence": the ids of the excerpts that support your status, like ["E1"]
- "reason": one short sentence quoting the deciding words
- "confidence": a number from 0.0 to 1.0

Example (for a different requirement):
{"status": "not_satisfied", "evidence": ["E2"], "reason": "The contract says payment within 60 days, not 30.", "confidence": 0.85}

Lessons from earlier mistakes (worked examples on other documents; do not copy their values):

Lesson 1: A clause with a different number or condition than the requirement contradicts it: not_satisfied, not satisfied.
REQUIREMENT: the supplier must deliver all goods within 14 days of the order date
EXCERPTS:
[E1] Delivery: The supplier shall deliver all goods within 30 days of the order date.
{"status": "not_satisfied", "evidence": ["E1"], "reason": "The supplier shall deliver all goods within 30 days of the order date.", "confidence": 0.85}
