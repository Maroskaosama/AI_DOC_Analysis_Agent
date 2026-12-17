r"""LangGraph orchestrator (Phase 0: question answering end to end).

classify -> ingest -> retrieve -> answer -> END
              \-> unsupported (compare / extract / verify arrive in Phase 1)

Guards enforced here: max steps, repeated-call loop guard, token budget for
context, bounded query rewrite, citation check (no citation, no claim).
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from agent import llm, prompts
from agent.mcp_client import call_tool
from common.config import get_settings
from common.schemas import Chunk
from common.telemetry import span, task_latency, tasks

Workflow = Literal["qa", "compare", "extract", "verify"]


class AgentState(TypedDict, total=False):
    user_id: str
    session_id: str
    request: str
    filenames: list[str]
    autonomy_mode: str
    workflow: Workflow
    doc_ids: list[str]
    ocr_pages: dict[str, list[int]]
    chunks: list[dict]
    tool_calls: list[dict]
    step_count: int
    tokens_used: int
    cost_usd: float
    answer: str | None
    citations: list[dict]
    confidence: float
    status: Literal["running", "answered", "not_found", "failed", "unsupported", "guard_stop"]
    errors: list[str]


class GuardStop(Exception):
    pass


_MCP_SERVER: Any = None  # tests inject the in-process MCPServer here


def _args_hash(name: str, args: dict) -> str:
    return hashlib.sha256(f"{name}:{json.dumps(args, sort_keys=True)}".encode()).hexdigest()[:16]


async def _tool(state: AgentState, name: str, args: dict) -> dict:
    """Every tool call goes through here so guards apply uniformly.
    user_id always comes from the session state, never from the model."""
    s = get_settings()
    args = {**args, "user_id": state["user_id"]}
    h = _args_hash(name, args)
    calls = state.setdefault("tool_calls", [])
    if state.get("step_count", 0) >= s.max_steps:
        raise GuardStop(f"step limit {s.max_steps} reached")
    if sum(1 for c in calls if c["hash"] == h) >= 2:
        raise GuardStop(f"loop guard: {name} called 3 times with identical arguments")
    state["step_count"] = state.get("step_count", 0) + 1
    resp = await call_tool(name, args, server=_MCP_SERVER)
    calls.append(
        {"tool": name, "args": {k: v for k, v in args.items() if k != "user_id"}, "hash": h, "ok": resp.ok,
         "attempts": resp.attempts, "error": resp.error.model_dump(mode="json") if resp.error else None}
    )
    if not resp.ok:
        state.setdefault("errors", []).append(f"{name}: {resp.error.code.value} ({resp.error.message})")
    return resp.model_dump(mode="json")


def _track(state: AgentState, r: llm.LLMResult) -> None:
    state["tokens_used"] = state.get("tokens_used", 0) + r.input_tokens + r.output_tokens
    state["cost_usd"] = state.get("cost_usd", 0.0) + r.cost_usd


def _system() -> dict:
    return {"role": "system", "content": prompts.load("system")}


# ---------------- nodes ----------------

async def classify(state: AgentState) -> AgentState:
    with span("node.classify"):
        r = llm.complete([_system(), {"role": "user", "content": prompts.render("classify", request=state["request"])}], "classify", json_mode=True)
        _track(state, r)
        try:
            wf = llm.parse_json(r.text).get("workflow", "qa")
        except ValueError:
            wf = "qa"
        state["workflow"] = wf if wf in ("qa", "compare", "extract", "verify") else "qa"
        return state


async def ingest(state: AgentState) -> AgentState:
    with span("node.ingest", files=len(state.get("filenames", []))):
        doc_ids, ocr = [], {}
        for fn in state.get("filenames", []):
            res = await _tool(state, "parse_document", {"filename": fn})
            if res["ok"]:
                doc_ids.append(res["data"]["doc_id"])
                if res["data"].get("ocr_pages"):
                    ocr[fn] = res["data"]["ocr_pages"]
        state["doc_ids"] = doc_ids
        state["ocr_pages"] = ocr
        if state.get("filenames") and not doc_ids:
            # Every uploaded file failed to parse: stop here instead of searching
            # older documents and spending LLM calls on a query rewrite.
            state["status"] = "failed"
        return state


async def retrieve(state: AgentState) -> AgentState:
    s = get_settings()
    with span("node.retrieve"):
        query = state["request"]
        args = {"query": query, "top_k": s.search_top_k, "doc_ids": state.get("doc_ids") or None}
        res = await _tool(state, "search_document", args)
        chunks = res["data"]["chunks"] if res["ok"] else []
        if res["ok"] and not chunks:  # one bounded rewrite, then give up
            r = llm.complete([_system(), {"role": "user", "content": prompts.render("rewrite_query", question=query)}], "rewrite_query", json_mode=True)
            _track(state, r)
            try:
                new_q = llm.parse_json(r.text).get("query") or query
            except ValueError:
                new_q = query
            if new_q != query:
                res = await _tool(state, "search_document", {**args, "query": new_q})
                chunks = res["data"]["chunks"] if res["ok"] else []
        state["chunks"] = _fit_budget(chunks, s.token_budget)
        if not res["ok"]:
            state["status"] = "failed"
        return state


def _fit_budget(chunks: list[dict], budget_tokens: int) -> list[dict]:
    """Keep the highest-scoring chunks that fit the context budget (~0.75 words per token)."""
    out, used = [], 0
    for c in chunks:
        cost = int(len(c["text"].split()) / 0.75)
        if used + cost > budget_tokens * 0.5:  # half the budget for context, half for everything else
            break
        out.append(c)
        used += cost
    return out


async def answer(state: AgentState) -> AgentState:
    with span("node.answer") as sp:
        chunks = [Chunk(**c) for c in state.get("chunks", [])]
        if not chunks:
            state.update(answer=None, citations=[], confidence=0.0, status=state.get("status") or "not_found")
            if state["status"] == "running":
                state["status"] = "not_found"
            return state
        ids = {f"C{i + 1}": c for i, c in enumerate(chunks)}
        context = "\n\n".join(f"[{cid}] ({c.cite()})\n<<<\n{c.text}\n>>>" for cid, c in ids.items())
        r = llm.complete(
            [_system(), {"role": "user", "content": prompts.render("answer", chunks=context, question=state["request"])}],
            "answer",
            json_mode=True,
        )
        _track(state, r)
        try:
            out = llm.parse_json(r.text)
        except ValueError:
            out = {"answer": None, "citations": [], "confidence": 0.0}
        cited = [ids[c] for c in out.get("citations", []) if c in ids]  # drop invented citation ids
        ans = out.get("answer")
        if ans and not cited:  # no citation, no claim
            ans = None
        state["answer"] = ans
        ocr = state.get("ocr_pages", {})
        from_ocr = [c for c in cited if c.page in ocr.get(c.filename, [])]
        state["citations"] = [
            {"id": c.chunk_id, "source": c.cite() + (" (OCR)" if c in from_ocr else ""), "text": c.text[:300]} for c in cited
        ]
        conf = float(out.get("confidence") or 0.0) if ans else 0.0
        if from_ocr:  # OCR can misread digits, so OCR-only evidence never counts as high confidence
            conf = min(conf, 0.7)
        state["confidence"] = conf
        state["status"] = "answered" if ans else "not_found"
        sp.set_attribute("answer.status", state["status"])
        return state


async def unsupported(state: AgentState) -> AgentState:
    state["status"] = "unsupported"
    state["answer"] = f"The '{state['workflow']}' workflow is planned for Phase 1 and not implemented yet."
    return state


def _route(state: AgentState) -> str:
    return "ingest" if state["workflow"] == "qa" else "unsupported"


def _after_ingest(state: AgentState) -> str:
    return "end" if state.get("status") == "failed" else "retrieve"


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("classify", classify)
    g.add_node("ingest", ingest)
    g.add_node("retrieve", retrieve)
    g.add_node("answer", answer)
    g.add_node("unsupported", unsupported)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", _route, {"ingest": "ingest", "unsupported": "unsupported"})
    g.add_conditional_edges("ingest", _after_ingest, {"retrieve": "retrieve", "end": END})
    g.add_edge("retrieve", "answer")
    g.add_edge("answer", END)
    g.add_edge("unsupported", END)
    return g.compile()


_GRAPH = None


async def run_task(user_id: str, request: str, filenames: list[str], session_id: str | None = None,
                   autonomy_mode: str = "assist") -> AgentState:
    global _GRAPH
    _GRAPH = _GRAPH or build_graph()
    state: AgentState = {
        "user_id": user_id, "session_id": session_id or uuid.uuid4().hex[:12], "request": request,
        "filenames": filenames, "autonomy_mode": autonomy_mode, "step_count": 0, "tool_calls": [],
        "tokens_used": 0, "cost_usd": 0.0, "status": "running", "errors": [],
    }
    start = time.perf_counter()
    with span("agent.task", **{"session.id": state["session_id"], "user.hash": hashlib.sha256(user_id.encode()).hexdigest()[:12]}) as sp:
        try:
            state = await _GRAPH.ainvoke(state)
        except GuardStop as e:
            state.update(status="guard_stop", answer=None)
            state.setdefault("errors", []).append(str(e))
        sp.set_attribute("workflow", state.get("workflow", "unknown"))
        sp.set_attribute("task.status", state["status"])
        sp.set_attribute("task.tokens", state.get("tokens_used", 0))
    elapsed = time.perf_counter() - start
    task_latency.record(elapsed, {"workflow": state.get("workflow", "unknown")})
    tasks.add(1, {"workflow": state.get("workflow", "unknown"), "status": state["status"]})
    state["latency_s"] = round(elapsed, 3)  # type: ignore[typeddict-unknown-key]
    return state
