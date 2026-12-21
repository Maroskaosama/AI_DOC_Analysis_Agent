r"""Multi-agent variant for the C8 ablation: Supervisor, Extractor and Verifier sharing persistent state.

The production system is the single planner-executor agent in agent/graph.py (plan, Scope: "multi-agent exists
only as an ablation"). This module runs the same work split across three agents so the ablation measures what
the extra agents buy and cost on the same eval cases (evaluation/ablation.py).

    Supervisor  classify -> ingest -> plan                        tools: parse_document
         |  (state saved to SQLite, the next agent loads it)
    Extractor   runs the evidence steps of the plan               tools: search_document, extract_fields,
                                                                         calculate_totals, compare_documents
         |
    Verifier    runs requirement checks, writes the QA answer,    tools: check_requirements, search_document
                verifies every claim, then reviews the findings          (fallback evidence only)
                with its own model call ("review")
         |
    Supervisor  its own model call ("supervise") may add an escalation (never remove one), then escalate/report

Shared state: every hand-off appends the full state to the SQLite table `agent_state` (session_id, user_id,
version, agent). Each agent starts by loading the latest version from SQLite, not from memory, so the state is
persistent and shared: a crashed run can be inspected or resumed from the last completed agent.

Each agent has its own tool allowlist (least privilege) on top of the workflow allowlist in agent/planning.py;
a step outside the agent's allowlist is handed to the next agent, never run.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent import graph, llm, planning, prompts
from agent.graph import AgentState, GuardStop
from common.config import get_settings
from common.db import connect, init_db
from common.telemetry import (LOG, current_source, guard_trips, mark_error, set_task_attribute, span, task_context,
                              task_latency, tasks, user_hash)

AGENT_TOOLS = {
    "supervisor": frozenset({"parse_document"}),
    "extractor": frozenset({"search_document", "extract_fields", "calculate_totals", "compare_documents"}),
    "verifier": frozenset({"check_requirements", "search_document"}),
}
REVIEW_PENALTY_CONFIDENCE = 0.5   # a finding the Verifier disputes keeps at most this confidence (so it escalates)
PROMPT_DIR = "multi_agent_v1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_state (
    session_id  TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    agent       TEXT NOT NULL,
    state       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (session_id, version)
);
"""


# ---------------------------------------------------------------- shared state (SQLite blackboard)

def _db() -> Path:
    p = get_settings().db_path
    init_db(p)
    with connect(p) as conn:
        conn.executescript(SCHEMA)
    return p


def save_state(state: AgentState, agent: str) -> int:
    """Append the full state as the next version for this session. Scoped by user_id like every table."""
    p = _db()
    with connect(p) as conn:
        row = conn.execute("SELECT COALESCE(MAX(version), 0) v FROM agent_state WHERE session_id=? AND user_id=?",
                           (state["session_id"], state["user_id"])).fetchone()
        version = row["v"] + 1
        conn.execute("INSERT INTO agent_state (session_id, user_id, version, agent, state, created_at) VALUES (?,?,?,?,?,?)",
                     (state["session_id"], state["user_id"], version, agent, json.dumps(state, default=str),
                      datetime.now(timezone.utc).isoformat()))
    return version


def load_state(session_id: str, user_id: str) -> AgentState:
    with connect(_db()) as conn:
        row = conn.execute("SELECT state FROM agent_state WHERE session_id=? AND user_id=? ORDER BY version DESC LIMIT 1",
                           (session_id, user_id)).fetchone()
    if row is None:
        raise KeyError(f"no shared state for session {session_id}")
    return json.loads(row["state"])


def history(session_id: str, user_id: str) -> list[dict]:
    with connect(_db()) as conn:
        rows = conn.execute("SELECT version, agent, created_at FROM agent_state WHERE session_id=? AND user_id=? ORDER BY version",
                            (session_id, user_id)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- agents

async def _run_steps(state: AgentState, agent: str) -> AgentState:
    """Execute plan steps while the next one belongs to this agent."""
    allowed = AGENT_TOOLS[agent]
    while state.get("status") == "running" and state.get("plan") and state["plan"][0]["tool"] in allowed:
        state = await graph.execute(state)
        state = await graph.inspect(state)
    return state


async def supervisor_plan(state: AgentState) -> AgentState:
    with span("agent.supervisor", phase="plan"):
        state = await graph.classify(state)
        state = await graph.ingest(state)
        state = await graph.plan(state)
        return state


async def extractor(state: AgentState) -> AgentState:
    with span("agent.extractor", steps=len(state.get("plan", []))):
        return await _run_steps(state, "extractor")


async def verifier(state: AgentState) -> AgentState:
    with span("agent.verifier") as sp:
        state = await _run_steps(state, "verifier")
        if state.get("status") == "running" and state.get("plan"):
            # a step no agent may run (e.g. the plan put an extractor step after a verifier step): hand back once
            state = await _run_steps(state, "extractor")
            state = await _run_steps(state, "verifier")
        if state.get("status") == "running" and state.get("plan"):
            leftover = state["plan"][0]["tool"]
            guard_trips.add(1, {"guard": "agent_allowlist"})
            state.setdefault("errors", []).append(f"no agent may run {leftover} at this point; step dropped")
            state["plan"] = []
        state = await graph.compose(state)
        state = await graph.verify(state)
        disputed = await _review(state)
        sp.set_attribute("review.disputed", len(disputed))
        return state


async def _review(state: AgentState) -> list[str]:
    """The Verifier's own model call: dispute findings whose cited text does not show their values."""
    findings = state.get("findings", [])
    if not findings or state.get("status") == "planned":
        return []
    try:
        graph._check_budget(state)
    except GuardStop:
        return []
    ids = {f"F{i + 1}": f for i, f in enumerate(findings)}
    texts = {c["chunk_id"]: c["text"] for c in state.get("evidence", [])}
    listing = "\n".join(f"{k}: {f['type']}: {f.get('message', '')}: {', '.join(f.get('chunk_ids', []))}" for k, f in ids.items())
    evidence = "\n\n".join(f"[{cid}]\n<<<\n{t[:800]}\n>>>" for cid, t in list(texts.items())[:12])
    r = llm.complete([graph._system(), {"role": "user", "content": _render("review", findings=listing, evidence=evidence)}],
                     "review", json_mode=True)
    graph._track(state, r)
    try:
        disputed = [d for d in llm.parse_json(r.text).get("disputed", []) if d in ids]
    except (ValueError, AttributeError):
        disputed = []
    for d in disputed:
        f = ids[d]
        f["confidence"] = min(f["confidence"], REVIEW_PENALTY_CONFIDENCE)
        f["message"] = (f.get("message", "") + " (disputed by the verifier agent)")[:500]
    if disputed:  # a disputed finding now has low confidence, so it escalates; earlier reasons are kept
        state["escalation_reasons"] = list(dict.fromkeys(state.get("escalation_reasons", [])
                                                         + graph._escalation_reasons(state, 0)))
    return disputed


async def supervisor_finish(state: AgentState) -> AgentState:
    with span("agent.supervisor", phase="finish") as sp:
        if state.get("status") not in ("planned",):
            try:
                graph._check_budget(state)
                r = llm.complete([graph._system(), {"role": "user", "content": _render(
                    "supervise", request=state["request"], workflow=state["workflow"],
                    summary=graph._summary(state)[:1500], reasons=", ".join(state.get("escalation_reasons", [])) or "none")}],
                    "supervise", json_mode=True)
                graph._track(state, r)
                decision = str(llm.parse_json(r.text).get("decision", "report")).lower()
            except (ValueError, AttributeError, GuardStop):
                decision = "report"
            sp.set_attribute("supervisor.decision", decision)
            if decision == "escalate" and not state.get("escalation_reasons"):
                state["escalation_reasons"] = ["low_confidence"]  # the supervisor's doubt goes to a human
        if state.get("escalation_reasons"):
            state = await graph.escalate(state)
        return await graph.report(state)


def _render(name: str, **values: str) -> str:
    text = prompts.load(name, version=PROMPT_DIR)
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text


PIPELINE = (("supervisor", supervisor_plan), ("extractor", extractor), ("verifier", verifier),
            ("supervisor", supervisor_finish))


async def run_multi_task(user_id: str, request: str, filenames: list[str], session_id: str | None = None,
                         autonomy_mode: str = "assist") -> AgentState:
    """Same inputs and output shape as agent.graph.run_task, so the eval scores both the same way."""
    if autonomy_mode not in planning.MODE_POLICY:
        raise ValueError(f"unknown autonomy mode {autonomy_mode!r}")
    sid = session_id or uuid.uuid4().hex[:12]
    state: AgentState = {
        "user_id": user_id, "session_id": sid, "request": request, "filenames": filenames,
        "autonomy_mode": autonomy_mode, "step_count": 0, "tool_calls": [], "workflow": "qa", "call_attempts": {},
        "failed_tools": [], "tokens_used": 0, "cost_usd": 0.0, "status": "running", "errors": [], "doc_ids": [],
        "ocr_pages": {}, "findings": [], "requirements": [], "evidence": [], "escalation": None,
    }
    save_state(state, "init")
    start = time.perf_counter()
    source = current_source()
    with task_context(**{"session.id": sid, "user_id_hash": user_hash(user_id), "architecture": "multi_agent"}), \
            span("agent.task", autonomy_mode=autonomy_mode) as sp:
        handoffs = []
        for role, fn in PIPELINE:
            state = load_state(sid, user_id)          # every agent reads the shared state from SQLite
            before = state.get("tokens_used", 0)
            state = await fn(state)
            save_state(state, role)
            handoffs.append({"agent": role, "tokens": state.get("tokens_used", 0) - before,
                             "steps": state.get("step_count", 0)})
        wf = state.get("workflow", "unknown")
        set_task_attribute("workflow", wf)
        sp.set_attribute("workflow", wf)
        sp.set_attribute("task.status", state["status"])
        if state["status"] in ("failed", "guard_stop"):
            mark_error(sp, f"task {state['status']}")
        elapsed = time.perf_counter() - start
        labels = {"workflow": wf, "source": source, "model": get_settings().llm_model}
        task_latency.record(elapsed, labels)
        tasks.add(1, {**labels, "status": state["status"]})
        LOG.info("multi-agent task %s workflow=%s status=%s", sid, wf, state["status"])
    state["latency_s"] = round(elapsed, 3)  # type: ignore[typeddict-unknown-key]
    state["handoffs"] = handoffs  # type: ignore[typeddict-unknown-key]
    state["architecture"] = "multi_agent"  # type: ignore[typeddict-unknown-key]
    return state
