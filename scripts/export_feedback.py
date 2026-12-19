"""User thumbs-down -> eval candidates (Phase 4 feedback loop; same review flow as failing traces).

    python -m scripts.export_feedback                       # the app's database (DATA_DIR)
    python -m scripts.export_feedback --db data/aidoc.sqlite3 --since 2026-12-20

Each thumbs-down becomes one candidate in evaluation/dataset/candidates/ in the eval case format, with
`"split": "candidate"`, `"needs_review": true` and an `observed` block (what the agent answered, its findings,
escalation reasons, model, prompt version, the user's comment). Expected fields are left null: the reviewer
fills them in from the documents, then promotes the case into dev/ as evaluation/dataset/candidates/README.md
says. Nothing here is scored or used for tuning until a person does that, and nothing goes to held-out.
Text was redacted when it was stored (common/feedback.py) and is redacted again here.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

from scripts.export_failures import CANDIDATES, _redact, write


def candidate_from_feedback(row: dict) -> dict:
    snap = row["snapshot"]
    key = f"{row['user_id']}|{row['session_id']}|{row['feedback_id']}"
    return _redact({
        "case_id": "FB_" + hashlib.sha256(key.encode()).hexdigest()[:10],
        "split": "candidate", "needs_review": True, "source": "user_feedback",
        "derived_from": None, "scenario": {"qa": "qa", "compare": "invoice_comparison", "extract": "extraction",
                                           "verify": "requirement_check"}.get(row["workflow"]),
        "tags": ["from_feedback"],
        "state": {"user_id": None, "autonomy_mode": None, "documents": snap.get("filenames", [])},
        "conversation": [{"role": "user", "content": row["request"]}],
        "expected_tool_calls": None, "expected_result": None, "expected_escalation": None,
        "observed": {"rating": row["rating"], "comment": row["comment"], "status": row["status"],
                     "workflow": row["workflow"], "answer": snap.get("answer"), "findings": snap.get("findings"),
                     "requirements": snap.get("requirements"), "escalation_reasons": snap.get("escalation_reasons"),
                     "tool_calls": snap.get("tool_calls"), "model": snap.get("model"),
                     "prompt_version": snap.get("prompt_version"), "created_at": row["created_at"]},
        "review_notes": "From a user's thumbs-down. Copy the user's documents into dev/docs/ (with consent), then fill "
                        "in the expected tool calls, result and escalation from the documents, not from the answer.",
    })


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Export thumbs-down feedback as eval candidates")
    p.add_argument("--db", type=Path, help="SQLite database (default: DATA_DIR/aidoc.sqlite3)")
    p.add_argument("--since", help="ISO date; only feedback from then on")
    p.add_argument("--out", type=Path, default=CANDIDATES)
    a = p.parse_args(argv)
    from common.config import get_settings
    from common.feedback import all_negative

    db = a.db or get_settings().db_path
    rows = all_negative(db, a.since)
    paths = write([candidate_from_feedback(r) for r in rows], a.out)
    print(f"{len(rows)} thumbs-down -> {len(paths)} candidates in {a.out} (needs_review: true)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
