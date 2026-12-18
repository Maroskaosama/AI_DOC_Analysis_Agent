"""Unit and smoke tests for Phase 1 step 4 UI (C3 UX + C13 human oversight)."""
from __future__ import annotations

from pathlib import Path

import pytest

from agent import graph
from app import components as ui
from common import approval
from common.config import get_settings
from mcp_server import tools

ROOT = Path(__file__).resolve().parents[1]


# ---------------- confidence badges ----------------

def test_badge_thresholds_and_reasons():
    hi = ui.badge(0.95)
    assert hi["level"] == "High"
    assert hi["color"] == "green"
    assert "High (0.95)" == hi["label"]

    edge_hi = ui.badge(0.8)
    assert edge_hi["level"] == "High"

    med = ui.badge(0.75, ["needed a retry", "OCR text"])
    assert med["level"] == "Medium"
    assert med["color"] == "orange"
    assert "needed a retry" in med["label"]
    assert "OCR text" in med["label"]

    edge_med = ui.badge(0.6)
    assert edge_med["level"] == "Medium"

    low = ui.badge(0.5, ["value not found in the cited text", "partly read"])
    assert low["level"] == "Low"
    assert low["color"] == "red"
    assert "value not found in the cited text" in low["label"]
    assert "partly read" in low["label"]


def test_finding_and_extraction_badge_reasons():
    result = {
        "citations": [{"id": "c1", "source": "scan.pdf p.1 (OCR)", "text": "Total 100"}],
        "evidence": [{"chunk_id": "c1", "doc_id": "d1", "filename": "scan.pdf", "page": 1, "text": "Total 100"}],
        "ocr_pages": {"scan.pdf": [1]},
        "extracted": {
            "d1": {
                "filename": "scan.pdf",
                "kind": "invoice",
                "fields": {"invoice_number": "INV-1", "total": "100", "lines": []},
                "valid": False,
                "attempts": 2,
                "missing": ["supplier"],
                "invalid": ["due_date"],
                "invalid_details": ["due_date: unrecognized date"],
                "corrections": ["line 1: discount row, sign made consistent (-100)"],
                "confidence": 0.5,
            }
        },
    }
    finding = {
        "type": "total_mismatch",
        "field": "total",
        "line": None,
        "left": "100",
        "right": "90",
        "doc_ids": ["d1"],
        "severity": "critical",
        "confidence": 0.5,
        "chunk_ids": ["c1"],
        "message": "Totals differ (value not found in the cited text)",
    }
    fb = ui.finding_badge(finding, result)
    assert fb["level"] == "Low"
    assert set(fb["reasons"]) == {"value not found in the cited text", "OCR text", "needed a retry", "partly read"}

    eb = ui.extraction_badge(result["extracted"]["d1"], result)
    assert eb["level"] == "Low"
    assert set(eb["reasons"]) == {"needed a retry", "partly read", "OCR text"}

    fmt = ui.format_extraction(result["extracted"]["d1"], result)
    assert any(h["value"] == "not in document" for h in fmt["headers"])
    assert fmt["invalid_notes"] == ["could not read: due_date: unrecognized date"]
    assert fmt["correction_notes"] == ["corrected: line 1: discount row, sign made consistent (-100)"]


# ---------------- status cards & helpers ----------------

@pytest.mark.parametrize(
    "status,kind,color",
    [
        ("answered", "answered", "green"),
        ("escalated", "escalated", "amber"),
        ("planned", "planned", "blue"),
        ("failed", "failed", "red"),
        ("guard_stop", "guard_stop", "red"),
        ("not_found", "not_found", "grey"),
    ],
)
def test_card_choice_per_status(status, kind, color):
    card = ui.card_for_status(status)
    assert card["kind"] == kind
    assert card["color"] == color


def test_failure_and_guard_stop_details():
    failed = {
        "autonomy_mode": "assist",
        "tool_calls": [
            {"tool": "extract_fields", "ok": False, "attempts": 3, "error": {"code": "internal_error", "message": "injected fault"}}
        ],
        "errors": ["extract_fields: internal_error (injected fault)"],
    }
    fd = ui.failure_details(failed)
    assert fd["failed_calls"][0]["tool"] == "extract_fields"
    assert fd["failed_calls"][0]["attempts"] == 3
    assert "try Agent mode" in fd["next_steps"]

    stopped = {"errors": ["step limit 10 reached"]}
    gd = ui.guard_stop_details(stopped)
    assert any("Step limit reached" in r for r in gd["reasons"])


def test_findings_rows_enforces_no_citation_no_claim():
    result = {
        "evidence": [{"chunk_id": "c1", "doc_id": "d1", "filename": "inv.pdf", "page": 1, "text": "Total 200"}],
        "findings": [
            {"type": "total_mismatch", "field": "total", "left": "200", "right": "150", "severity": "critical",
             "confidence": 0.95, "chunk_ids": ["c1"], "message": "Mismatch"},
            {"type": "supplier_mismatch", "field": "supplier", "left": "A", "right": "B", "severity": "critical",
             "confidence": 0.95, "chunk_ids": [], "message": "Uncited finding"},
        ],
    }
    rows = ui.findings_rows(result)
    assert len(rows) == 1
    assert rows[0]["type"] == "total mismatch"


# ---------------- approval path (C13) ----------------

def test_approval_path_and_token_protections():
    user_id = "alice_user"
    session_id = "sess_1"
    subject = "INV-2041 vs PO-0815"

    token = approval.issue(user_id, session_id, "approve", subject)
    resp = tools.record_decision({
        "user_id": user_id,
        "session_id": session_id,
        "decision": "approve",
        "subject": subject,
        "approver": "alice",
        "note": "Checked with vendor",
        "approval_token": token,
    })
    assert resp.ok, resp.error
    audit_id = resp.data["audit_id"]

    # Audit log row exists for user_id with actor "human:alice" and is invisible to other users.
    rows = ui.load_audit_rows(get_settings().db_path, user_id)
    assert len(rows) == 1
    assert rows[0]["audit_id"] == audit_id
    assert rows[0]["actor"] == "human:alice"
    assert rows[0]["action"] == "decision.approve"
    assert rows[0]["subject"] == subject
    assert ui.load_audit_rows(get_settings().db_path, "other_user") == []

    # Replayed token is refused.
    replay = tools.record_decision({
        "user_id": user_id,
        "session_id": session_id,
        "decision": "approve",
        "subject": subject,
        "approver": "alice",
        "note": "",
        "approval_token": token,
    })
    assert not replay.ok
    assert "already used" in replay.error.message

    # Token issued for another user is refused.
    other_user_token = approval.issue("bob_user", session_id, "approve", subject)
    wrong_user = tools.record_decision({
        "user_id": user_id,
        "session_id": session_id,
        "decision": "approve",
        "subject": subject,
        "approver": "alice",
        "note": "",
        "approval_token": other_user_token,
    })
    assert not wrong_user.ok
    assert "does not match" in wrong_user.error.message

    # Token issued for another subject is refused.
    other_subj_token = approval.issue(user_id, session_id, "approve", "INV-9999 vs PO-0001")
    wrong_subj = tools.record_decision({
        "user_id": user_id,
        "session_id": session_id,
        "decision": "approve",
        "subject": subject,
        "approver": "alice",
        "note": "",
        "approval_token": other_subj_token,
    })
    assert not wrong_subj.ok
    assert "does not match" in wrong_subj.error.message


# ---------------- escalate node audit row ----------------

@pytest.mark.asyncio
async def test_escalate_node_writes_agent_audit_row():
    state = {
        "user_id": "esc_user",
        "session_id": "sess_esc",
        "workflow": "compare",
        "escalation_reasons": ["total_difference"],
        "findings": [
            {
                "type": "total_mismatch",
                "field": "total",
                "left": "250.00",
                "right": "200.00",
                "severity": "critical",
                "confidence": 0.95,
                "chunk_ids": ["c1"],
                "message": "Invoice total 250.00 differs from PO total 200.00",
            }
        ],
        "requirements": [],
        "evidence": [
            {"chunk_id": "c1", "doc_id": "d1", "filename": "inv.pdf", "page": 1, "text": "Total: 250.00"}
        ],
    }
    out = await graph.escalate(state)
    assert out["escalation"] is not None

    rows = ui.load_audit_rows(get_settings().db_path, "esc_user")
    assert len(rows) == 1
    assert rows[0]["actor"] == "agent"
    assert rows[0]["action"] == "escalate"
    assert rows[0]["detail"]["reasons"] == ["total_difference"]
    assert rows[0]["detail"]["summary"]


# ---------------- verdict stamp & next steps ----------------

def test_verdict_stamp_and_human_decision_override():
    assert ui.verdict_stamp("escalated")["text"] == "Needs your review"
    assert ui.verdict_stamp("not_found")["tone"] == "neutral"
    approved = ui.verdict_stamp("escalated", {"ok": True, "data": {"decision": "approve", "approver": "alice"}})
    assert approved == {"text": "Approved by alice", "tone": "ok", "color": ui.STAMP_INKS["ok"]}
    refused = ui.verdict_stamp("escalated", {"ok": False, "error": {"message": "expired"}})
    assert refused["text"] == "Needs your review"
    assert "&lt;b&gt;" in ui.stamp_html({"text": "<b>", "color": "#000"})  # escaped


def test_failure_next_step_for_missing_documents():
    fd = ui.failure_details({"autonomy_mode": "assist", "tool_calls": [],
                             "errors": ["a comparison needs at least two documents"]})
    assert fd["next_steps"] == ["upload both documents you want compared"]


# ---------------- Streamlit smoke tests ----------------

def test_streamlit_main_and_audit_pages_load_without_exceptions():
    from streamlit.testing.v1 import AppTest

    at_main = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=15)
    at_main.run()
    assert not at_main.exception, f"main.py raised: {at_main.exception}"
    from app.components import AUTONOMY_SAFETY_NOTE
    assert any(AUTONOMY_SAFETY_NOTE in c.value for c in at_main.sidebar.caption), "safety note missing from sidebar"

    at_audit = AppTest.from_file(str(ROOT / "app" / "pages" / "2_Audit_log.py"), default_timeout=15)
    at_audit.run()
    assert not at_audit.exception, f"2_Audit_log.py raised: {at_audit.exception}"


def _escalated_result():
    return {
        "status": "escalated", "workflow": "compare", "answer": "1 issue(s) found.", "confidence": 0.95,
        "filenames": ["inv.pdf", "po.pdf"], "citations": [], "requirements": [], "tool_calls": [], "errors": [],
        "evidence": [{"chunk_id": "c1", "doc_id": "d1", "filename": "inv.pdf", "page": 1, "text": "Total 250.00"}],
        "findings": [{"type": "total_mismatch", "field": "total", "left": "250.00", "right": "200.00",
                      "doc_ids": ["d1", "d2"], "severity": "critical", "confidence": 0.95, "chunk_ids": ["c1"],
                      "message": "Totals differ"}],
        "extracted": {}, "escalation": {"reasons": ["total_difference"], "summary": "Totals differ.",
                                       "findings": [], "requirements": [], "evidence": []},
    }


def _buttons(at, label):
    return [b for b in at.button if b.label == label]


def test_approval_buttons_only_on_escalated_and_locked_after_decision():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=15)
    at.session_state["last_result"] = _escalated_result()
    at.run()
    assert not at.exception
    assert _buttons(at, "Approve") and not _buttons(at, "Approve")[0].disabled

    at.session_state["decision_outcome"] = {"ok": True, "data": {"audit_id": 7, "decision": "approve",
                                                              "approver": "alice"}}
    at.run()
    assert _buttons(at, "Approve")[0].disabled and _buttons(at, "Reject")[0].disabled
    assert any("Decision recorded (#7)" in m.value for m in at.success)

    failed = {**_escalated_result(), "status": "failed"}
    at2 = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=15)
    at2.session_state["last_result"] = failed
    at2.run()
    assert not at2.exception
    assert not _buttons(at2, "Approve") and not _buttons(at2, "Reject")
