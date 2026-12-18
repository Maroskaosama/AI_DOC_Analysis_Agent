"""Plain display and approval helpers for the Streamlit UI so they can be unit-tested."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from agent.mcp_client import call_tool
from common import approval
from common.db import connect, init_db
from common.schemas import ID_PATTERN, ToolResponse

AUTONOMY_MODES: tuple[str, ...] = ("manual", "assist", "agent")

AUTONOMY_DESCRIPTIONS: dict[str, str] = {
    "manual": "Manual: only proposes a plan.",
    "assist": "Assist: runs it and stops at the first problem.",
    "agent": "Agent: also recovers on its own.",
}

AUTONOMY_SAFETY_NOTE = "No mode can approve, reject or pay; that needs you."

EXAMPLE_REQUESTS: list[tuple[str, str]] = [
    ("Compare invoice vs PO", "Does this invoice match the PO?"),
    ("Extract invoice fields", "Extract all invoice fields"),
    (
        "Check contract requirements",
        "Check these requirements: payment within 30 days; the supplier must provide a 12 month warranty; delivery must be insured",
    ),
]

ESCALATION_REASON_TEXT: dict[str, str] = {
    "guard_stop": "A safety limit stopped the task.",
    "tool_failure": "A tool failed after its retries.",
    "low_confidence": "Some values could not be read reliably.",
    "unverified": "A value could not be found in its cited source.",
    "total_difference": "The totals differ by more than the allowed tolerance.",
    "supplier_mismatch": "The suppliers on the documents do not match.",
    "critical_requirement_unclear": "A critical requirement could not be confirmed from the documents.",
    "approval_requested": "This request requires a human decision.",
}

STATUS_CARDS: dict[str, dict[str, str]] = {
    "answered": {"kind": "answered", "color": "green", "title": "Result"},
    "escalated": {"kind": "escalated", "color": "amber", "title": "Human review required"},
    "planned": {"kind": "planned", "color": "blue", "title": "Proposed plan (Manual mode)"},
    "failed": {"kind": "failed", "color": "red", "title": "Task failed"},
    "guard_stop": {"kind": "guard_stop", "color": "red", "title": "Stopped by safety guard"},
    "not_found": {
        "kind": "not_found",
        "color": "grey",
        "title": "Not in your documents — nothing was guessed",
    },
}


# Ink colours for the verdict stamp, the one bold element of the page.
STAMP_INKS: dict[str, str] = {
    "ok": "#2F6B4E",       # green-black ink
    "review": "#9A5B00",   # amber ink
    "fail": "#A3312B",     # red ink
    "plan": "#1E3F73",     # ink blue
    "neutral": "#5B6470",  # graphite
}

_STAMPS: dict[str, tuple[str, str]] = {
    "answered": ("Answered from your documents", "ok"),
    "escalated": ("Needs your review", "review"),
    "planned": ("Plan only, nothing was run", "plan"),
    "failed": ("Could not finish", "fail"),
    "guard_stop": ("Stopped by a safety limit", "fail"),
    "not_found": ("Not in your documents", "neutral"),
}


def verdict_stamp(status: str, outcome: dict[str, Any] | None = None) -> dict[str, str]:
    """Stamp text and ink for a result. A recorded human decision replaces the agent's verdict."""
    if outcome and outcome.get("ok") and outcome.get("data"):
        d = outcome["data"]
        approved = d.get("decision") == "approve"
        text = f"{'Approved' if approved else 'Rejected'} by {d.get('approver', 'reviewer')}"
        tone = "ok" if approved else "fail"
    else:
        text, tone = _STAMPS.get(status, (status.replace("_", " ").capitalize(), "neutral"))
    return {"text": text, "tone": tone, "color": STAMP_INKS[tone]}


def stamp_html(stamp: dict[str, str]) -> str:
    text = html.escape(stamp["text"])
    return (f'<div class="aidoc-stamp" role="status" style="--ink:{stamp["color"]}">'
            f'<span>{text}</span></div>')


# Small, scoped stylesheet: only classes prefixed aidoc- plus focus/motion rules.
APP_CSS = """
<style>
.aidoc-stamp { display:inline-block; margin:.25rem 0 1rem; padding:3px; border:2px solid var(--ink);
  border-radius:6px; transform:rotate(-1.5deg); color:var(--ink); }
.aidoc-stamp span { display:block; padding:.35rem .9rem; border:1px solid var(--ink); border-radius:3px;
  font-family:Spectral, serif; font-weight:600; font-size:1.35rem; letter-spacing:.01em; line-height:1.2; }
.aidoc-slip { border-left:3px solid #1E3F73; background:#FFFFFF; padding:.6rem .9rem; margin:.25rem 0 .6rem;
  border-radius:0 4px 4px 0; font-size:.92rem; line-height:1.5; white-space:pre-wrap; max-width:80ch; }
.aidoc-slip cite { display:block; font-style:normal; font-weight:700; color:#1E3F73; margin-bottom:.25rem; }
.aidoc-answer { font-size:1.15rem; line-height:1.6; max-width:72ch; }
:focus-visible { outline:3px solid #1E3F73 !important; outline-offset:2px; }
@media (prefers-reduced-motion: reduce) { .aidoc-stamp { transform:none; } * { transition:none !important; } }
@media (max-width: 640px) { .aidoc-stamp span { font-size:1.1rem; } }
</style>
"""


def slip_html(source: str, text: str) -> str:
    """A citation slip: the source line and its exact text."""
    return f'<div class="aidoc-slip"><cite>{html.escape(source)}</cite>{html.escape(text)}</div>'


def card_for_status(status: str) -> dict[str, str]:
    """Return the card spec (kind, color, title) for an agent result status."""
    return dict(STATUS_CARDS.get(status, {"kind": "unknown", "color": "grey", "title": f"Status: {status}"}))


def badge(confidence: float, reasons: list[str] | None = None) -> dict[str, Any]:
    """Build a confidence badge dict with level, color, numeric score, reasons and label."""
    score = max(0.0, min(1.0, float(confidence)))
    if score >= 0.8:
        level, color = "High", "green"
    elif score >= 0.6:
        level, color = "Medium", "orange"
    else:
        level, color = "Low", "red"
    clean_reasons = list(dict.fromkeys(r for r in (reasons or []) if r))
    suffix = f" — {', '.join(clean_reasons)}" if clean_reasons else ""
    return {
        "level": level,
        "color": color,
        "confidence": round(score, 2),
        "reasons": clean_reasons,
        "label": f"{level} ({score:.2f}){suffix}",
    }


def _chunk_is_ocr(chunk_id: str, citations_by_id: dict[str, dict], evidence_by_id: dict[str, dict],
                  ocr_pages: dict[str, list[int]]) -> bool:
    cit = citations_by_id.get(chunk_id)
    if cit and str(cit.get("source", "")).endswith("(OCR)"):
        return True
    ev = evidence_by_id.get(chunk_id)
    if ev and ev.get("page") in ocr_pages.get(ev.get("filename", ""), []):
        return True
    return False


def _citation_maps(result: dict[str, Any]) -> tuple[dict[str, dict], dict[str, dict], dict[str, list[int]]]:
    citations_by_id = {c["id"]: c for c in result.get("citations", []) if "id" in c}
    evidence_by_id = {c["chunk_id"]: c for c in result.get("evidence", []) if "chunk_id" in c}
    if result.get("escalation"):
        for c in result["escalation"].get("evidence", []):
            if "chunk_id" in c:
                evidence_by_id.setdefault(c["chunk_id"], c)
    ocr_pages = result.get("ocr_pages") or {}
    return citations_by_id, evidence_by_id, ocr_pages


def finding_badge(finding: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Compute the confidence badge and reasons for a single finding."""
    citations_by_id, evidence_by_id, ocr_pages = _citation_maps(result)
    extracted = result.get("extracted") or {}
    reasons: list[str] = []
    if "value not found in the cited text" in str(finding.get("message", "")).lower():
        reasons.append("value not found in the cited text")
    if any(_chunk_is_ocr(cid, citations_by_id, evidence_by_id, ocr_pages) for cid in finding.get("chunk_ids", [])):
        reasons.append("OCR text")
    for doc_id in finding.get("doc_ids", []):
        ext = extracted.get(doc_id)
        if not ext:
            continue
        if ext.get("attempts", 1) >= 2:
            reasons.append("needed a retry")
        if not ext.get("valid", True):
            reasons.append("partly read")
    return badge(finding.get("confidence", 0.0), reasons)


def requirement_badge(req: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Compute the confidence badge and reasons for a single requirement result."""
    citations_by_id, evidence_by_id, ocr_pages = _citation_maps(result)
    reasons: list[str] = []
    if any(_chunk_is_ocr(cid, citations_by_id, evidence_by_id, ocr_pages) for cid in req.get("chunk_ids", [])):
        reasons.append("OCR text")
    return badge(req.get("confidence", 0.0), reasons)


def extraction_badge(ext: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Compute the confidence badge and reasons for an extracted document."""
    ocr_pages = result.get("ocr_pages") or {}
    citations = result.get("citations") or []
    fn = ext.get("filename", "")
    reasons: list[str] = []
    if ext.get("attempts", 1) >= 2:
        reasons.append("needed a retry")
    if not ext.get("valid", True):
        reasons.append("partly read")
    if ocr_pages.get(fn) or any(str(c.get("source", "")).startswith(fn) and str(c.get("source", "")).endswith("(OCR)") for c in citations if fn):
        reasons.append("OCR text")
    return badge(ext.get("confidence", 0.0), reasons)


def answer_badge(result: dict[str, Any]) -> dict[str, Any]:
    """Compute the overall confidence badge for an answered result."""
    reasons: list[str] = []
    ocr_pages = result.get("ocr_pages") or {}
    if any(str(c.get("source", "")).endswith("(OCR)") for c in result.get("citations", [])) or any(ocr_pages.values()):
        reasons.append("OCR text")
    for ext in (result.get("extracted") or {}).values():
        if ext.get("attempts", 1) >= 2:
            reasons.append("needed a retry")
        if not ext.get("valid", True):
            reasons.append("partly read")
    for f in result.get("findings") or []:
        if "value not found in the cited text" in str(f.get("message", "")).lower():
            reasons.append("value not found in the cited text")
    return badge(result.get("confidence", 0.0), reasons)


def chunk_sources(chunk_ids: list[str], result: dict[str, Any]) -> list[dict[str, str]]:
    """Resolve chunk_ids to displayable {source, text} dicts."""
    citations_by_id, evidence_by_id, ocr_pages = _citation_maps(result)
    out: list[dict[str, str]] = []
    for cid in chunk_ids:
        if cid in evidence_by_id:
            ev = evidence_by_id[cid]
            ocr_tag = " (OCR)" if ev.get("page") in ocr_pages.get(ev.get("filename", ""), []) else ""
            out.append({"source": f"{ev['filename']} p.{ev['page']}{ocr_tag}", "text": ev.get("text", "")})
        elif cid in citations_by_id:
            cit = citations_by_id[cid]
            out.append({"source": cit.get("source", cid), "text": cit.get("text", "")})
    return out


def findings_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Build display rows for findings; drops any finding without citations (no citation, no claim)."""
    rows: list[dict[str, Any]] = []
    extracted = result.get("extracted") or {}
    for f in result.get("findings", []):
        sources = chunk_sources(f.get("chunk_ids", []), result)
        if not sources:
            continue
        ids = list(f.get("doc_ids") or [])
        names = [(extracted.get(d) or {}).get("filename") for d in ids]
        rows.append({
            "left_label": (names[0] if names and names[0] else "First document"),
            "right_label": (names[1] if len(names) > 1 and names[1] else "Second document"),
            "type": str(f.get("type", "")).replace("_", " "),
            "field": f.get("field") or "—",
            "line": f.get("line") or "—",
            "left": "—" if f.get("left") is None else str(f.get("left")),
            "right": "—" if f.get("right") is None else str(f.get("right")),
            "severity": f.get("severity", "warning"),
            "badge": finding_badge(f, result),
            "message": f.get("message", ""),
            "sources": sources,
        })
    return rows


def format_extraction(ext: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Prepare header fields, line items, warnings and badge for an extracted document."""
    fields = dict(ext.get("fields") or {})
    lines = list(fields.pop("lines", []) or [])
    missing_set = set(ext.get("missing") or [])
    headers: list[dict[str, str]] = []
    seen: set[str] = set()
    for k, v in fields.items():
        seen.add(k)
        if k in missing_set or v in (None, ""):
            val = "not in document" if k in missing_set else "—"
        else:
            val = str(v)
        headers.append({"field": k.replace("_", " "), "value": val, "missing": k in missing_set})
    for k in ext.get("missing") or []:
        if k != "lines" and k not in seen:
            headers.append({"field": k.replace("_", " "), "value": "not in document", "missing": True})
    invalid_notes = [f"could not read: {d}" for d in (ext.get("invalid_details") or ext.get("invalid") or [])]
    correction_notes = [f"corrected: {c}" for c in (ext.get("corrections") or [])]
    return {
        "filename": ext.get("filename", "document"),
        "kind": str(ext.get("kind", "")).replace("_", " "),
        "badge": extraction_badge(ext, result),
        "headers": headers,
        "lines": lines,
        "invalid_notes": invalid_notes,
        "correction_notes": correction_notes,
    }


def failure_details(result: dict[str, Any]) -> dict[str, Any]:
    """Summarize failed tool calls, retry counts, and suggested next steps."""
    failed_calls = [tc for tc in result.get("tool_calls", []) if not tc.get("ok", True)]
    mode = result.get("autonomy_mode", "assist")
    errors_text = " ".join(result.get("errors", [])).lower()
    next_steps: list[str] = []
    if "at least two documents" in errors_text or "fewer than two documents" in errors_text:
        next_steps.append("upload both documents you want compared")
    elif "needs uploaded documents" in errors_text:
        next_steps.append("upload a document first")
    if any(tc.get("tool") == "parse_document" for tc in failed_calls):
        next_steps.append("re-upload a clearer scan")
    other_failures = [tc for tc in failed_calls if tc.get("tool") != "parse_document"]
    if mode == "assist" and other_failures:
        next_steps.append("try Agent mode")
    if other_failures or not next_steps:
        next_steps.append("try again later")
    items = []
    for tc in failed_calls:
        err = tc.get("error") or {}
        items.append({
            "tool": tc.get("tool", "unknown"),
            "attempts": int(tc.get("attempts", 1)),
            "message": err.get("message") or "tool call failed",
            "code": err.get("code") or "error",
        })
    return {
        "failed_calls": items,
        "errors": list(result.get("errors", [])),
        "next_steps": list(dict.fromkeys(next_steps)),
    }


def guard_stop_details(result: dict[str, Any]) -> dict[str, Any]:
    """Translate guard_stop errors into plain words."""
    errors = list(result.get("errors", []))
    plain: list[str] = []
    for e in errors:
        low = e.lower()
        if "step limit" in low:
            plain.append(f"Step limit reached ({e}).")
        elif "token budget" in low:
            plain.append(f"Token budget reached ({e}).")
        elif "loop guard" in low:
            plain.append(f"Loop guard fired: the same tool call was repeated too many times ({e}).")
        elif "human decision" in low or "record_decision" in low:
            plain.append("Human-only action blocked: the agent is not allowed to record decisions.")
        elif "not allowed" in low:
            plain.append(f"Tool allowlist guard fired ({e}).")
        else:
            plain.append(e)
    return {
        "reasons": plain or ["A safety guard stopped the task before it could finish."],
        "errors": errors,
    }


def escalation_reasons_plain(reasons: list[str]) -> list[str]:
    """Convert EscalationReason codes into plain-English sentences."""
    return [ESCALATION_REASON_TEXT.get(r, r.replace("_", " ")) for r in reasons]


def approval_subject(result: dict[str, Any], filenames: list[str] | None = None) -> str:
    """Build a short, stable subject string for record_decision."""
    ids: list[str] = []
    for ext in (result.get("extracted") or {}).values():
        fields = ext.get("fields") or {}
        doc_num = fields.get("invoice_number") or fields.get("po_number") or fields.get("receipt_number")
        if doc_num:
            ids.append(str(doc_num).strip())
    if len(ids) >= 2:
        return " vs ".join(ids[:2])[:200]
    if len(ids) == 1:
        return ids[0][:200]
    files = list(filenames or result.get("filenames") or [])
    if len(files) >= 2:
        return " vs ".join(files[:2])[:200]
    if len(files) == 1:
        return files[0][:200]
    return (result.get("request") or "document review")[:200]


def validate_approver(approver: str) -> str | None:
    """Return an error message if reviewer name is invalid, else None."""
    name = approver.strip()
    if not name:
        return "Reviewer name is required."
    if not re.fullmatch(ID_PATTERN, name):
        return "Reviewer name may contain letters, digits, _ and - only (no spaces)."
    return None


async def submit_decision(
    *,
    user_id: str,
    session_id: str,
    decision: str,
    subject: str,
    approver: str,
    note: str = "",
    server: Any = None,
) -> ToolResponse:
    """Issue a single-use human approval token in the UI and call record_decision."""
    token = approval.issue(user_id, session_id, decision, subject)
    return await call_tool(
        "record_decision",
        {
            "user_id": user_id,
            "session_id": session_id,
            "decision": decision,
            "subject": subject,
            "approver": approver.strip(),
            "note": note.strip(),
            "approval_token": token,
        },
        server=server,
    )


def load_audit_rows(db_path: Path, user_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """Load this user's audit_log rows newest first. Strictly filtered by user_id."""
    init_db(db_path)
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT audit_id, ts, session_id, actor, action, detail "
            "FROM audit_log WHERE user_id = ? ORDER BY audit_id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            detail = json.loads(r["detail"])
        except (ValueError, TypeError):
            detail = {"raw": str(r["detail"])}
        subject = detail.get("subject") or detail.get("summary") or ""
        note = detail.get("note") or (", ".join(detail.get("reasons", [])) if detail.get("reasons") else "")
        out.append({
            "audit_id": r["audit_id"],
            "time": r["ts"],
            "session_id": r["session_id"],
            "actor": r["actor"],
            "action": r["action"],
            "subject": subject,
            "note": note,
            "detail": detail,
        })
    return out


NAV_PAGES = [
    ("main.py", "Analyse documents", ":material/description:"),
    ("pages/2_Audit_log.py", "Audit log", ":material/history:"),
]


def sidebar_nav() -> None:
    """Labelled page links (Streamlit's own list would show the file name "main").

    Paths are relative to the entry script, app/main.py. When a page runs on its own
    (e.g. AppTest on the audit page) the links can't resolve, so they are skipped.
    """
    import streamlit as st
    from streamlit.errors import StreamlitAPIException

    try:
        for path, label, icon in NAV_PAGES:
            st.page_link(path, label=label, icon=icon)
    except StreamlitAPIException:
        return
    st.divider()
