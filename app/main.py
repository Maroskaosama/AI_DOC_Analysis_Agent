"""Streamlit UI. Run: streamlit run app/main.py"""
from __future__ import annotations

import asyncio
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from agent.graph import run_task  # noqa: E402
from common.config import get_settings  # noqa: E402
from common.db import init_db  # noqa: E402
from common.schemas import ALLOWED_EXTENSIONS  # noqa: E402
from common.telemetry import setup_telemetry  # noqa: E402

setup_telemetry("aidoc-app")
s = get_settings()
init_db(s.db_path)

st.set_page_config(page_title="AI Doc", layout="wide")
st.title("AI Doc")
st.caption("Agentic document analysis. Answers come only from your documents, with page citations.")

with st.sidebar:
    # Phase 0: a simple user id. Every document and query is scoped to it.
    user_id = st.text_input("User ID", value=st.session_state.get("user_id", "demo_user"))
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", user_id):
        st.error("User ID may contain letters, digits, _ and - only.")
        st.stop()
    st.session_state["user_id"] = user_id
    st.session_state.setdefault("session_id", uuid.uuid4().hex[:12])
    autonomy = st.radio("Autonomy", ["manual", "assist", "agent"], index=1,
                        help="Manual: the agent only proposes a plan. Assist: it runs the plan and stops at the first problem. Agent: it also recovers on its own (replans, fallback tools). No mode can approve or record a decision: that needs you.")
    st.caption(f"Model: `{s.llm_model}` · prompts `{s.prompt_version}`")

uploaded = st.file_uploader("Upload documents", type=[e.strip(".") for e in ALLOWED_EXTENSIONS], accept_multiple_files=True)
user_dir = s.upload_dir / user_id
user_dir.mkdir(parents=True, exist_ok=True)
filenames: list[str] = []
for f in uploaded or []:
    if f.size > s.max_upload_mb * 1024 * 1024:
        st.error(f"{f.name}: larger than {s.max_upload_mb} MB")
        continue
    safe = re.sub(r"[^A-Za-z0-9_\-. ]", "_", Path(f.name).name)[:120]
    (user_dir / safe).write_bytes(f.getvalue())
    filenames.append(safe)

question = st.text_input("What do you need?", placeholder="What is the payment deadline?")
if st.button("Run", type="primary", disabled=not question):
    with st.spinner("Working..."):
        result = asyncio.run(run_task(user_id, question, filenames, st.session_state["session_id"], autonomy))

    status = result["status"]
    if status == "answered":
        conf = result.get("confidence", 0.0)
        badge = "High" if conf >= 0.8 else "Medium" if conf >= 0.6 else "Low"
        st.success(result["answer"])
        st.caption(f"Confidence: {badge} ({conf:.2f})")
        st.subheader("Evidence")
        for c in result.get("citations", []):
            with st.expander(c["source"]):
                st.text(c["text"])
    elif status == "not_found":
        st.warning("I could not find this in your documents. Nothing was guessed.")
    elif status == "planned":
        st.info(result["answer"])
    elif status == "escalated":
        st.warning(result["answer"])
    elif status == "unsupported":
        st.info(result["answer"])
    else:
        st.error("The task could not finish. Partial details are below; no result was invented.")
    if status in ("answered", "escalated") and result.get("workflow") != "qa":
        for f in result.get("findings", []):
            st.markdown(f"- **{f['type'].replace('_', ' ')}** ({f['severity']}, confidence {f['confidence']:.2f}): {f['message']}")
        for r in result.get("requirements", []):
            st.markdown(f"- **{r['status'].replace('_', ' ')}**: {r['requirement']}")
        if result.get("citations"):
            st.subheader("Evidence")
            for c in result["citations"]:
                with st.expander(c["source"]):
                    st.text(c["text"])
    if result.get("escalation"):
        st.caption("Escalated to a human: " + ", ".join(result["escalation"]["reasons"]).replace("_", " ")
                   + ". The approval card comes in Phase 1 step 4.")
    for e in result.get("errors", []):
        st.caption(f"⚠ {e}")
    with st.expander("Agent trace"):
        st.json({"workflow": result.get("workflow"), "steps": result.get("step_count"),
                 "tokens": result.get("tokens_used"), "latency_s": result.get("latency_s"),
                 "plan_source": result.get("plan_source"), "plan_error": result.get("plan_error"),
                 "tool_calls": result.get("tool_calls")})
