"""User feedback on agent results (Phase 4: feedback collection, C10/C11, lecture 11's improvement loop).

    UI thumbs up / down (+ optional comment and corrected value)  ->  feedback table (per user, redacted)
    aidoc_feedback metric (Grafana)                                ->  satisfaction by workflow over time
    scripts/export_feedback.py                                     ->  negative feedback becomes eval candidates
                                                                       in evaluation/dataset/candidates/ for a
                                                                       human to label (never straight into dev)

Memory-poisoning rules (MAESTRO L2): feedback is stored per user and is never read back into a prompt, an
exemplar or another user's session. A correction ("the total is 1,250.00") is only kept in `corrections` when a
named human approves it, it stays scoped to that user, and it expires after 90 days. Free text is PII-redacted
before it is stored.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from common.db import CORRECTION_TTL_DAYS, connect, init_db
from common.redaction import redact

FEEDBACK_SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    rating      TEXT NOT NULL CHECK (rating IN ('up', 'down')),
    workflow    TEXT NOT NULL,
    status      TEXT NOT NULL,
    request     TEXT NOT NULL,        -- redacted, truncated
    comment     TEXT NOT NULL,        -- redacted, truncated
    snapshot    TEXT NOT NULL,        -- JSON: filenames, answer, findings, escalation reasons, model, prompt version
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id);
"""
FEEDBACK_TTL_DAYS = 90
_HUMAN = re.compile(r"^[A-Za-z][A-Za-z0-9_\- .]{1,63}$")


class FeedbackError(ValueError):
    pass


def init_feedback(db_path: Path) -> None:
    init_db(db_path)
    with connect(db_path) as conn:
        conn.executescript(FEEDBACK_SCHEMA)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def snapshot(result: dict[str, Any], filenames: list[str] | None = None) -> dict[str, Any]:
    """What the user saw, enough to rebuild an eval case later. No document text."""
    from common.config import effective_prompt_version, get_settings

    return {"filenames": list(filenames or []), "workflow": result.get("workflow"), "status": result.get("status"),
            "answer": redact((result.get("answer") or "")[:500]),
            "findings": [{"type": f.get("type"), "field": f.get("field")} for f in result.get("findings") or []],
            "requirements": [{"requirement": redact(r.get("requirement", ""))[:200], "status": r.get("status")}
                             for r in result.get("requirements") or []],
            "escalation_reasons": result.get("escalation_reasons") or [],
            "tool_calls": [c.get("tool") for c in result.get("tool_calls") or []],
            "model": get_settings().llm_model, "prompt_version": effective_prompt_version()}


def record_feedback(db_path: Path, *, user_id: str, session_id: str, rating: Literal["up", "down"], request: str,
                    result: dict[str, Any], filenames: list[str] | None = None, comment: str = "") -> int:
    if rating not in ("up", "down"):
        raise FeedbackError("rating must be 'up' or 'down'")
    init_feedback(db_path)
    now = _now()
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO feedback (user_id, session_id, rating, workflow, status, request, comment, snapshot, "
            "created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (user_id, session_id, rating, str(result.get("workflow") or "unknown"), str(result.get("status") or "unknown"),
             redact(request)[:500], redact(comment)[:1000], json.dumps(snapshot(result, filenames)),
             now.isoformat(), (now + timedelta(days=FEEDBACK_TTL_DAYS)).isoformat()))
        fid = int(cur.lastrowid)
    try:
        from common.telemetry import feedback_counter
        feedback_counter.add(1, {"rating": rating, "workflow": str(result.get("workflow") or "unknown")})
    except Exception:  # telemetry must never break the UI
        pass
    return fid


def list_feedback(db_path: Path, user_id: str, rating: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """One user's feedback only (every query filters on user_id)."""
    init_feedback(db_path)
    q = "SELECT * FROM feedback WHERE user_id=?" + (" AND rating=?" if rating else "") + " ORDER BY feedback_id DESC LIMIT ?"
    args: list[Any] = [user_id] + ([rating] if rating else []) + [limit]
    with connect(db_path) as conn:
        rows = [dict(r) for r in conn.execute(q, args)]
    for r in rows:
        r["snapshot"] = json.loads(r["snapshot"])
    return rows


def all_negative(db_path: Path, since: str | None = None) -> list[dict[str, Any]]:
    """Every user's thumbs-down, for the offline export to eval candidates (an operator job, not the agent)."""
    init_feedback(db_path)
    with connect(db_path) as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM feedback WHERE rating='down' AND created_at >= ? ORDER BY feedback_id", (since or "",))]
    for r in rows:
        r["snapshot"] = json.loads(r["snapshot"])
    return rows


def add_correction(db_path: Path, *, user_id: str, payload: dict[str, Any], approved_by: str) -> int:
    """Store a corrected value only with a named human approver; scoped to the user; expires in 90 days."""
    if not approved_by or approved_by.lower().startswith(("agent", "ai", "model", "system")) or not _HUMAN.match(approved_by):
        raise FeedbackError("a correction needs the name of the person who approves it")
    init_db(db_path)
    now = _now()
    clean = {k: redact(str(v))[:300] for k, v in payload.items()}
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO corrections (user_id, payload, approved_by, created_at, expires_at) VALUES (?,?,?,?,?)",
            (user_id, json.dumps(clean), f"human:{approved_by}", now.isoformat(),
             (now + timedelta(days=CORRECTION_TTL_DAYS)).isoformat()))
        return int(cur.lastrowid)


def list_corrections(db_path: Path, user_id: str) -> list[dict[str, Any]]:
    init_db(db_path)
    with connect(db_path) as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM corrections WHERE user_id=? AND expires_at >= ? ORDER BY correction_id DESC",
            (user_id, _now().isoformat()))]
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


def purge_expired_feedback(db_path: Path) -> int:
    init_feedback(db_path)
    with connect(db_path) as conn:
        return conn.execute("DELETE FROM feedback WHERE expires_at < ?", (_now().isoformat(),)).rowcount


def satisfaction(db_path: Path, user_id: str | None = None) -> dict[str, Any]:
    """Share of thumbs-up per workflow (one user, or all users for the operator report)."""
    init_feedback(db_path)
    q = "SELECT workflow, rating, COUNT(*) n FROM feedback" + (" WHERE user_id=?" if user_id else "") + " GROUP BY workflow, rating"
    with connect(db_path) as conn:
        rows = conn.execute(q, [user_id] if user_id else []).fetchall()
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        out.setdefault(r["workflow"], {"up": 0, "down": 0})[r["rating"]] = r["n"]
    return {wf: {**v, "satisfaction": round(v["up"] / (v["up"] + v["down"]), 3)} for wf, v in out.items()}
