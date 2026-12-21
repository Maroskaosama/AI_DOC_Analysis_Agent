"""Phase 4 feedback collection: per-user isolation, redaction, human-approved corrections, export to candidates."""
import json

import pytest

from common import feedback as fb

RESULT = {"workflow": "compare", "status": "escalated", "answer": "1 issue found. Contact a@b.com",
          "findings": [{"type": "unit_price_mismatch", "field": "unit_price", "message": "x"}],
          "escalation_reasons": ["total_difference"], "tool_calls": [{"tool": "extract_fields"}]}


def _db(tmp):
    return tmp / "aidoc.sqlite3"


def test_feedback_is_stored_redacted(isolated_settings):
    db = _db(isolated_settings)
    fb.record_feedback(db, user_id="u1", session_id="s1", rating="down", request="Mail me at x@y.com",
                       result=RESULT, filenames=["inv.pdf"], comment="Wrong, call +20 100 123 4567")
    row = fb.list_feedback(db, "u1")[0]
    assert "x@y.com" not in row["request"] and "[EMAIL]" in row["request"]
    assert "123 4567" not in row["comment"]
    assert "a@b.com" not in json.dumps(row["snapshot"])
    assert row["snapshot"]["findings"] == [{"type": "unit_price_mismatch", "field": "unit_price"}]
    assert row["snapshot"]["model"] == "fake"


def test_feedback_is_isolated_per_user(isolated_settings):
    db = _db(isolated_settings)
    fb.record_feedback(db, user_id="u1", session_id="s1", rating="up", request="q", result=RESULT)
    fb.record_feedback(db, user_id="u2", session_id="s2", rating="down", request="q", result=RESULT)
    assert [r["user_id"] for r in fb.list_feedback(db, "u1")] == ["u1"]
    assert [r["user_id"] for r in fb.list_feedback(db, "u2")] == ["u2"]
    assert fb.satisfaction(db, "u1") == {"compare": {"up": 1, "down": 0, "satisfaction": 1.0}}


def test_rating_must_be_up_or_down(isolated_settings):
    with pytest.raises(fb.FeedbackError):
        fb.record_feedback(_db(isolated_settings), user_id="u1", session_id="s", rating="meh", request="q", result=RESULT)


def test_correction_needs_a_human_approver(isolated_settings):
    db = _db(isolated_settings)
    for bad in ("", "agent", "AI assistant", "system", "x"):
        with pytest.raises(fb.FeedbackError):
            fb.add_correction(db, user_id="u1", payload={"field": "total", "value": "1.00"}, approved_by=bad)
    fb.add_correction(db, user_id="u1", payload={"field": "total", "value": "1250.00"}, approved_by="Maro")
    rows = fb.list_corrections(db, "u1")
    assert rows[0]["approved_by"] == "human:Maro" and rows[0]["payload"]["value"] == "1250.00"
    assert fb.list_corrections(db, "u2") == []


def test_feedback_never_reaches_prompts():
    """Memory-poisoning control: nothing in the agent or the tools reads the feedback or corrections tables."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for folder in ("agent", "mcp_server"):
        for f in (root / folder).rglob("*.py"):
            text = f.read_text()
            assert "FROM feedback" not in text and "FROM corrections" not in text and "common.feedback" not in text, f


def test_expired_feedback_is_purged(isolated_settings):
    from common.db import connect, purge_expired

    db = _db(isolated_settings)
    fb.record_feedback(db, user_id="u1", session_id="s1", rating="up", request="q", result=RESULT)
    with connect(db) as conn:
        conn.execute("UPDATE feedback SET expires_at='2000-01-01'")
    assert purge_expired(db) >= 1 and fb.list_feedback(db, "u1") == []


def test_thumbs_down_become_review_only_candidates(isolated_settings):
    from scripts.export_feedback import main

    db = _db(isolated_settings)
    fb.record_feedback(db, user_id="u1", session_id="s1", rating="down", request="Does the invoice match?",
                       result=RESULT, filenames=["inv.pdf", "po.pdf"], comment="missed the quantity")
    fb.record_feedback(db, user_id="u1", session_id="s1", rating="up", request="q", result=RESULT)
    out = isolated_settings / "cands"
    assert main(["--db", str(db), "--out", str(out)]) == 0
    files = list(out.glob("FB_*.json"))
    assert len(files) == 1
    c = json.loads(files[0].read_text())
    assert c["split"] == "candidate" and c["needs_review"] and c["expected_result"] is None
    assert c["scenario"] == "invoice_comparison" and c["state"]["documents"] == ["inv.pdf", "po.pdf"]
    assert main(["--db", str(db), "--out", str(out)]) == 0 and len(list(out.glob("FB_*.json"))) == 1  # idempotent


def test_feedback_metric_is_on_a_dashboard():
    from monitoring.build_dashboards import render

    assert "aidoc_feedback_total" in render()["experiments.json"]
