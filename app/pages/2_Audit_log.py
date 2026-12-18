"""Audit log viewer (C13 human oversight). Scoped strictly to the session user_id."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from app.components import load_audit_rows, sidebar_nav  # noqa: E402
from common.config import get_settings  # noqa: E402
from common.schemas import ID_PATTERN  # noqa: E402

st.set_page_config(page_title="Audit log | AI Doc", layout="wide")
st.title("Audit log")
st.caption("Every escalation by the agent and every decision by a person, for your User ID. Newest first.")

with st.sidebar:
    sidebar_nav()
    user_id =st.text_input("User ID", value=st.session_state.get("user_id", "demo_user"))
    if not re.fullmatch(ID_PATTERN, user_id):
        st.error("User ID may contain letters, digits, _ and - only.")
        st.stop()
    st.session_state["user_id"] = user_id

rows = load_audit_rows(get_settings().db_path, user_id)
if not rows:
    st.info(f"Nothing recorded yet for {user_id}. Escalations and decisions appear here as they happen.")
else:
    st.dataframe(
        [
            {
                "ID": r["audit_id"],
                "Time (UTC)": r["time"],
                "Actor": r["actor"],
                "Action": r["action"],
                "Subject / Summary": r["subject"],
                "Note / Reasons": r["note"],
            }
            for r in rows
        ],
        width="stretch",
        hide_index=True,
    )
