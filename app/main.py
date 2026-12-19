"""Streamlit UI (thin layer over app.components). Run: streamlit run app/main.py"""
from __future__ import annotations

import asyncio
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from agent.graph import run_task  # noqa: E402
from app import components as ui  # noqa: E402
from common.config import get_settings  # noqa: E402
from common.db import init_db  # noqa: E402
from common.feedback import FeedbackError, add_correction, record_feedback  # noqa: E402
from common.schemas import ALLOWED_EXTENSIONS, ID_PATTERN  # noqa: E402
from common.telemetry import setup_telemetry  # noqa: E402

setup_telemetry("aidoc-app")
s = get_settings()
init_db(s.db_path)

st.set_page_config(page_title="AI Doc", layout="wide")
st.markdown(ui.APP_CSS, unsafe_allow_html=True)


def _badge_md(b: dict) -> str:
    return f":{b['color']}[**{b['label']}**]"


def _run_agent(user_id: str, request: str, filenames: list[str], mode: str) -> None:
    stage = ("Reading your request and writing a plan..." if mode == "manual"
             else "Reading documents, running checks and verifying every claim against its source...")
    with st.spinner(stage):
        result = asyncio.run(run_task(user_id, request, filenames, st.session_state["session_id"], mode))
    st.session_state["last_result"] = result
    st.session_state["last_request"] = request
    st.session_state["last_filenames"] = list(filenames)
    st.session_state["decision_outcome"] = None
    st.session_state["feedback_done"] = False


def _slips(sources: list[dict]) -> None:
    for src in sources:
        st.markdown(ui.slip_html(src["source"], src["text"]), unsafe_allow_html=True)


def _render_citations(citations: list[dict]) -> None:
    if not citations:
        return
    st.subheader("Where this comes from")
    _slips([{"source": c.get("source", "Source"), "text": c.get("text", "")} for c in citations])


def _render_findings(result: dict) -> None:
    rows = ui.findings_rows(result)
    if not rows:
        return
    st.subheader("Differences found")
    st.dataframe(
        [{"Type": r["type"], "Field": r["field"], "Line": r["line"], "Left": r["left"], "Right": r["right"],
          "Severity": r["severity"], "Confidence": r["badge"]["label"]} for r in rows],
        width="stretch", hide_index=True,
    )
    for i, r in enumerate(rows, 1):
        with st.expander(f"{i}. {r['type'].capitalize()}: source text"):
            if r["message"]:
                st.write(r["message"])
            _slips(r["sources"])


def _render_requirements(result: dict) -> None:
    reqs = result.get("requirements") or []
    if not reqs:
        return
    st.subheader("Requirements")
    for r in reqs:
        b = ui.requirement_badge(r, result)
        status_label = r["status"].replace("_", " ").capitalize()
        crit = " (critical)" if r.get("critical") else ""
        with st.container(border=True):
            st.markdown(f"**{status_label}**{crit}: {r['requirement']}  \nConfidence: {_badge_md(b)}")
            if r.get("reason"):
                st.caption(r["reason"])
            sources = ui.chunk_sources(r.get("chunk_ids", []), result)
            if sources:
                with st.expander("Source text"):
                    _slips(sources)


def _render_extractions(result: dict) -> None:
    extracted = result.get("extracted") or {}
    if not extracted:
        return
    st.subheader("Fields read from each document")
    for ext in extracted.values():
        fmt = ui.format_extraction(ext, result)
        with st.container(border=True):
            st.markdown(f"**{fmt['filename']}** ({fmt['kind']}). Confidence: {_badge_md(fmt['badge'])}")
            for note in fmt["correction_notes"]:
                st.info(note)
            for note in fmt["invalid_notes"]:
                st.warning(note)
            if fmt["headers"]:
                st.dataframe([{"Field": h["field"], "Value": h["value"]} for h in fmt["headers"]],
                             width="stretch", hide_index=True)
            if fmt["lines"]:
                st.caption("Line items")
                st.dataframe(fmt["lines"], width="stretch", hide_index=True)


def _render_escalation(result: dict, user_id: str, filenames: list[str]) -> None:
    esc = result.get("escalation") or {}
    st.markdown(f'<p class="aidoc-answer">{ui.html.escape(esc.get("summary") or result.get("answer") or "")}</p>',
                unsafe_allow_html=True)
    st.markdown("**Why a person needs to look**")
    for reason in ui.escalation_reasons_plain(esc.get("reasons", [])):
        st.markdown(f"- {reason}")

    rows = ui.findings_rows(result)
    if rows:
        st.markdown("**Side by side**")
        for r in rows:
            with st.container(border=True):
                st.markdown(f"**{r['type'].capitalize()}** ({r['field']}"
                            + (f", line: {r['line']}" if r["line"] != "—" else "") + f"). {_badge_md(r['badge'])}")
                c1, c2 = st.columns(2)
                c1.caption(r["left_label"])
                c1.markdown(f"**{r['left']}**")
                c2.caption(r["right_label"])
                c2.markdown(f"**{r['right']}**")
                with st.expander("Source text"):
                    _slips(r["sources"])

    evidence = esc.get("evidence") or []
    if evidence and not rows:
        st.markdown("**Source text**")
        ocr = result.get("ocr_pages") or {}
        _slips([{"source": f"{c.get('filename', 'doc')} p.{c.get('page', '?')}"
                 + (" (OCR)" if c.get("page") in ocr.get(c.get("filename", ""), []) else ""),
                 "text": c.get("text", "")} for c in evidence])

    _decision_form(result, user_id, filenames)


def _decision_form(result: dict, user_id: str, filenames: list[str]) -> None:
    st.divider()
    st.subheader("Your decision")
    subject = ui.approval_subject(result, filenames)
    outcome = st.session_state.get("decision_outcome")
    locked = bool(outcome and outcome.get("ok"))
    st.caption(f"Deciding on: {subject}")
    reviewer = st.text_input("Your name (required)", key="reviewer_name", placeholder="e.g. alice", disabled=locked)
    note = st.text_input("Note (optional)", key="reviewer_note", disabled=locked,
                         placeholder="Why you are approving or rejecting")
    col_a, col_r = st.columns(2)
    clicked = None
    if col_a.button("Approve", type="primary", width="stretch", disabled=locked):
        clicked = "approve"
    if col_r.button("Reject", width="stretch", disabled=locked):
        clicked = "reject"

    if clicked:
        err = ui.validate_approver(reviewer)
        if err:
            st.error(err)
        else:
            resp = asyncio.run(ui.submit_decision(
                user_id=user_id, session_id=st.session_state["session_id"], decision=clicked,
                subject=subject, approver=reviewer, note=note))
            out = resp.model_dump(mode="json")
            if out.get("ok"):
                out["data"]["approver"] = reviewer.strip()
            st.session_state["decision_outcome"] = out
            st.rerun()  # redraw the stamp with the human decision

    if outcome:
        if outcome.get("ok"):
            verb = "Approved" if outcome["data"]["decision"] == "approve" else "Rejected"
            st.success(f"Decision recorded (#{outcome['data']['audit_id']}). {verb}; see the Audit log page.")
        else:
            st.error(f"Decision not recorded: {(outcome.get('error') or {}).get('message', 'unknown error')}. "
                     "Click Approve or Reject again to issue a new approval.")


def _render_activity(result: dict) -> None:
    with st.expander("What the agent did"):
        st.markdown(f"Workflow: **{result.get('workflow', 'unknown')}**  \n"
                    f"Tokens used: **{result.get('tokens_used', 0)}**  \n"
                    f"Time taken: **{result.get('latency_s', 0)} s**")
        src = result.get("plan_source") or "unknown"
        if src == "template" and result.get("plan_error"):
            st.caption(f"Plan source: template (the model's plan was rejected: {result['plan_error']})")
        else:
            st.caption(f"Plan source: {src}")
        if result.get("plan_text"):
            st.text(result["plan_text"])
        calls = result.get("tool_calls") or []
        if calls:
            st.dataframe([{"Tool": tc.get("tool"), "OK": tc.get("ok"), "Attempts": tc.get("attempts", 1),
                           "Error": (tc.get("error") or {}).get("message", "")} for tc in calls],
                         width="stretch", hide_index=True)


def _feedback_form(result: dict, user_id: str) -> None:
    """Thumbs up / down on every result (Phase 4 feedback collection). Stored per user, redacted, never fed back
    into prompts; thumbs-down become eval candidates after human review (make export-feedback)."""
    key = f"fb_{st.session_state['session_id']}_{id(result)}"
    if st.session_state.get("feedback_for") == st.session_state.get("last_request") and st.session_state.get("feedback_done"):
        st.caption(":material/check: Thanks, your feedback was saved.")
        return
    with st.container(border=True):
        st.markdown("**Was this result right?**")
        comment = st.text_input("What was wrong or missing? (optional)", key=key + "_c",
                                placeholder="e.g. the total on page 2 is 1,250.00")
        up, down, _ = st.columns([1, 1, 4])
        rating = "up" if up.button(":material/thumb_up: Yes", key=key + "_u") else \
            "down" if down.button(":material/thumb_down: No", key=key + "_d") else None
        if rating:
            record_feedback(s.db_path, user_id=user_id, session_id=st.session_state["session_id"], rating=rating,
                            request=st.session_state.get("last_request", ""), result=result,
                            filenames=st.session_state.get("last_filenames", []), comment=comment)
            st.session_state["feedback_for"] = st.session_state.get("last_request")
            st.session_state["feedback_done"] = True
            st.rerun()
        if result.get("extracted"):
            with st.expander("Correct a value (needs your name as approver)"):
                fld = st.text_input("Field", key=key + "_f", placeholder="total")
                val = st.text_input("Correct value", key=key + "_v")
                who = st.text_input("Approved by", key=key + "_a", value=st.session_state.get("approver", ""))
                if st.button("Save correction", key=key + "_s", disabled=not (fld and val and who)):
                    try:
                        add_correction(s.db_path, user_id=user_id, approved_by=who,
                                       payload={"field": fld, "value": val, "request": st.session_state.get("last_request", "")})
                        st.success("Correction saved for your account (kept 90 days, used only for your review).")
                    except FeedbackError as e:
                        st.error(str(e))


# ---------------- Sidebar ----------------

with st.sidebar:
    ui.sidebar_nav()
    user_id =st.text_input("User ID", value=st.session_state.get("user_id", "demo_user"))
    if not re.fullmatch(ID_PATTERN, user_id):
        st.error("User ID may contain letters, digits, _ and - only.")
        st.stop()
    st.session_state["user_id"] = user_id
    st.session_state.setdefault("session_id", uuid.uuid4().hex[:12])

    autonomy = st.radio("How much the agent does on its own", list(ui.AUTONOMY_MODES), index=1,
                        format_func=str.capitalize,
                        captions=[ui.AUTONOMY_DESCRIPTIONS[m].split(": ", 1)[1] for m in ui.AUTONOMY_MODES])
    st.caption(f":material/verified_user: {ui.AUTONOMY_SAFETY_NOTE}")
    st.caption(f"Model: {s.llm_model}. Prompts: {s.prompt_version}.")


# ---------------- Ask ----------------

st.title("AI Doc")
st.write("Ask about your documents. Every answer points to the page it came from, and anything uncertain "
         "comes back to you to decide.")

uploaded = st.file_uploader("Your documents (PDF, Word or Excel)",
                            type=[e.strip(".") for e in ALLOWED_EXTENSIONS], accept_multiple_files=True)
user_dir = s.upload_dir / user_id
user_dir.mkdir(parents=True, exist_ok=True)
filenames: list[str] = []
for f in uploaded or []:
    if f.size > s.max_upload_mb * 1024 * 1024:
        st.error(f"{f.name} is larger than {s.max_upload_mb} MB. Upload a smaller file.")
        continue
    safe = re.sub(r"[^A-Za-z0-9_\-. ]", "_", Path(f.name).name)[:120]
    (user_dir / safe).write_bytes(f.getvalue())
    filenames.append(safe)

question = st.text_input("Your question", key="question", placeholder="When is the payment due?")
run_col, note_col = st.columns([1, 4], vertical_alignment="center")
run_clicked = run_col.button("Ask", type="primary", disabled=not question, width="stretch")
note_col.caption("The first answer takes 30 to 60 seconds while the model loads.")

if run_clicked:
    _run_agent(user_id, question, filenames, autonomy)


# ---------------- Result ----------------

result = st.session_state.get("last_result")
if result:
    st.divider()
    status = result.get("status", "failed")
    card = ui.card_for_status(status)
    outcome = st.session_state.get("decision_outcome") if card["kind"] == "escalated" else None
    st.markdown(ui.stamp_html(ui.verdict_stamp(status, outcome)), unsafe_allow_html=True)

    if card["kind"] == "answered":
        st.markdown(f'<p class="aidoc-answer">{ui.html.escape(result.get("answer") or "Done.")}</p>',
                    unsafe_allow_html=True)
        st.markdown(f"Confidence: {_badge_md(ui.answer_badge(result))}")
        _render_extractions(result)
        _render_findings(result)
        _render_requirements(result)
        _render_citations(result.get("citations") or [])

    elif card["kind"] == "escalated":
        _render_escalation(result, user_id, st.session_state.get("last_filenames", filenames))
        _render_requirements(result)
        _render_extractions(result)

    elif card["kind"] == "planned":
        with st.container(border=True):
            st.markdown("Nothing has been run yet. This is what the agent would do:")
            st.text(result.get("plan_text") or result.get("answer") or "")
        if st.button("Run this plan", type="primary"):
            _run_agent(user_id, st.session_state.get("last_request", question),
                       st.session_state.get("last_filenames", filenames), "assist")
            st.rerun()

    elif card["kind"] == "failed":
        info = ui.failure_details(result)
        lines = [f"Tool **{fc['tool']}** failed after {fc['attempts']} attempt(s): {fc['message']}"
                 for fc in info["failed_calls"]] or list(info["errors"])
        st.error("\n\n".join(lines + ["**Next step:** " + ", or ".join(info["next_steps"]) + "."]))
        _render_citations(result.get("citations") or [])

    elif card["kind"] == "guard_stop":
        info = ui.guard_stop_details(result)
        st.error("\n".join(f"- {r}" for r in info["reasons"]))

    elif card["kind"] == "not_found":
        with st.container(border=True):
            st.markdown(f"**{card['title']}**")
            st.caption("Try other words, or check that the right file is uploaded.")

    else:
        st.info(result.get("answer") or card["title"])

    if result.get("status") != "planned":
        _feedback_form(result, user_id)
    _render_activity(result)
