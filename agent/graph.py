r"""LangGraph orchestrator: classify -> plan -> execute (loop) -> report.

classify  picks the workflow (qa / compare / extract / verify)
plan      builds a bounded list of tool steps
execute   runs one step, inspects the result, and adjusts the plan
          (stop if no upload is readable, one query rewrite if search is empty)
report    writes the answer from cited evidence only

Phase 0 implements the QA workflow; the others report "not implemented yet".

Guards enforced here: max steps, repeated-call loop guard, token budget for
context, bounded query rewrite, citation check (no citation, no claim).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from agent import llm, prompts
from agent.mcp_client import call_tool
from common.config import get_settings
from common.schemas import AutonomyMode, Chunk
from common.telemetry import span, task_latency, tasks

Workflow = Literal["qa", "compare", "extract", "verify"]

CLASSIFY_MIN_CONFIDENCE = 0.7  # below this, fall back to qa
SUPPORT_MIN_OVERLAP = 0.5  # share of answer words that must appear in the cited chunks


class AgentState(TypedDict, total=False):
    user_id: str
    session_id: str
    request: str
    filenames: list[str]
    autonomy_mode: AutonomyMode
    workflow: Workflow
    plan: list[dict]
    rewrites_left: int
    doc_ids: list[str]
    ocr_pages: dict[str, list[int]]
    chunks: list[dict]
    tool_calls: list[dict]
    step_count: int
    tokens_used: int
    cost_usd: float
    context_tokens: int                   # tokens of document text placed in the prompt (context budget)
    # Phase 1 workflows. Values are model_dump(mode="json") of the common.schemas models,
    # so the state stays JSON-serializable for checkpointing and the multi-agent ablation.
    extracted: dict[str, dict]            # doc_id -> InvoiceSchema / POSchema / ReceiptSchema
    evidence: list[dict]                  # Chunk: the cited source text for findings
    findings: list[dict]                  # Finding
    requirements: list[dict]              # RequirementResult
    escalation: dict | None               # Escalation, when a human must decide
    answer: str | None
    citations: list[dict]
    confidence: float
    status: Literal["running", "answered", "not_found", "failed", "unsupported", "guard_stop", "escalated"]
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
            out = llm.parse_json(r.text)
        except ValueError:
            out = {}
        wf = out.get("workflow", "qa")
        try:
            conf = float(out.get("confidence", 1.0))
        except (TypeError, ValueError):
            conf = 0.0
        # Small models misroute plain questions; qa is the safe default when unsure.
        if wf not in ("qa", "compare", "extract", "verify") or conf < CLASSIFY_MIN_CONFIDENCE:
            wf = "qa"
        state["workflow"] = wf
        return state


async def plan(state: AgentState) -> AgentState:
    """Build a bounded list of steps for the chosen workflow.

    Phase 0 plans the QA workflow from a template; Phase 1 adds the other
    workflows and lets the model choose steps within an allowlist.
    """
    s = get_settings()
    with span("node.plan", workflow=state["workflow"]) as sp:
        if state["workflow"] != "qa":
            state["status"] = "unsupported"
            state["plan"] = []
            return state
        steps: list[dict] = [{"tool": "parse_document", "args": {"filename": fn}} for fn in state.get("filenames", [])]
        steps.append({"tool": "search_document", "args": {"query": state["request"], "top_k": s.search_top_k}})
        state["plan"] = steps[: s.max_steps]
        state["rewrites_left"] = 1
        sp.set_attribute("plan.steps", len(state["plan"]))
        return state


async def execute(state: AgentState) -> AgentState:
    """Run the next planned step, then inspect its result and adjust the plan."""
    step = state["plan"].pop(0)
    with span("node.execute", **{"step.tool": step["tool"]}):
        args = dict(step["args"])
        if step["tool"] == "search_document":
            args["doc_ids"] = state.get("doc_ids") or None
        res = await _tool(state, step["tool"], args)

        if step["tool"] == "parse_document":
            if res["ok"]:
                state.setdefault("doc_ids", []).append(res["data"]["doc_id"])
                if res["data"].get("ocr_pages"):
                    state.setdefault("ocr_pages", {})[step["args"]["filename"]] = res["data"]["ocr_pages"]
            last_parse = not any(st["tool"] == "parse_document" for st in state["plan"])
            if last_parse and state.get("filenames") and not state.get("doc_ids"):
                # Every uploaded file failed to parse: stop instead of searching
                # older documents and spending LLM calls on a query rewrite.
                state["status"] = "failed"
                state["plan"] = []

        elif step["tool"] == "search_document":
            if not res["ok"]:
                state["status"] = "failed"
                state["plan"] = []
                return state
            chunks = res["data"]["chunks"]
            if chunks:
                state["chunks"] = _fit_budget(chunks, get_settings().token_budget)
                state["context_tokens"] = sum(_est_tokens(c["text"]) for c in state["chunks"])
            elif state.get("rewrites_left", 0) > 0:  # one bounded rewrite, then give up
                state["rewrites_left"] -= 1
                new_q = _rewrite_query(state, step["args"]["query"])
                if new_q != step["args"]["query"]:
                    state["plan"].insert(0, {"tool": "search_document", "args": {**step["args"], "query": new_q}})
        return state


def _rewrite_query(state: AgentState, query: str) -> str:
    r = llm.complete([_system(), {"role": "user", "content": prompts.render("rewrite_query", question=query)}], "rewrite_query", json_mode=True)
    _track(state, r)
    try:
        return llm.parse_json(r.text).get("query") or query
    except ValueError:
        return query


def _est_tokens(text: str) -> int:
    return int(len(text.split()) / 0.75)  # ~0.75 words per token


def _fit_budget(chunks: list[dict], budget_tokens: int) -> list[dict]:
    """Keep the highest-scoring chunks that fit the context budget (~0.75 words per token)."""
    out, used = [], 0
    for c in chunks:
        cost = _est_tokens(c["text"])
        if used + cost > budget_tokens * 0.5:  # half the budget for context, half for everything else
            break
        out.append(c)
        used += cost
    return out


async def report(state: AgentState) -> AgentState:
    """Compose the answer from retrieved evidence; drop any claim without a valid citation."""
    with span("node.report") as sp:
        if state.get("status") == "unsupported":
            state["answer"] = f"The '{state['workflow']}' workflow is planned for Phase 1 and not implemented yet."
            return state
        if state.get("status") == "failed":
            state.update(answer=None, citations=[], confidence=0.0)
            return state
        chunks = [Chunk(**c) for c in state.get("chunks", [])]
        if not chunks:
            state.update(answer=None, citations=[], confidence=0.0, status="not_found")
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
        if ans and not _supported(str(ans), [c.text for c in cited]):
            # e.g. the model echoed a prompt placeholder: the cited text does not back the answer
            state.setdefault("errors", []).append("answer not supported by its citations; dropped")
            ans = None
        ocr = state.get("ocr_pages", {})
        from_ocr = [c for c in cited if c.page in ocr.get(c.filename, [])]
        state["citations"] = [
            {"id": c.chunk_id, "source": c.cite() + (" (OCR)" if c in from_ocr else ""), "text": c.text[:300]} for c in cited
        ]
        conf = float(out.get("confidence") or 0.0) if ans else 0.0
        if from_ocr:  # OCR can misread digits, so OCR-only evidence never counts as high confidence
            conf = min(conf, 0.7)
        state["answer"] = ans
        state["confidence"] = conf
        state["status"] = "answered" if ans else "not_found"
        sp.set_attribute("answer.status", state["status"])
        return state


_WORD = re.compile(r"[a-z0-9]+")
_FILLER = frozenset("a an and are as at be by for from in is it of on or that the this to was were with".split())


def _supported(answer: str, cited_texts: list[str]) -> bool:
    """Most of the answer's content words must appear in the cited text.

    shortcut: lexical overlap, not entailment; Phase 1's verify node should check
    each claim (numbers, dates, names) against its chunk instead."""
    if re.search(r"<[^>]+>", answer):  # template placeholder like <answer ...>
        return False
    words = [w for w in _WORD.findall(answer.lower()) if w not in _FILLER]
    if not words:
        return False
    source = set(_WORD.findall(" ".join(cited_texts).lower()))
    return sum(w in source for w in words) / len(words) >= SUPPORT_MIN_OVERLAP


def _next(state: AgentState) -> str:
    if state.get("status") == "running" and state.get("plan"):
        return "execute"
    return "report"


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("classify", classify)
    g.add_node("plan", plan)
    g.add_node("execute", execute)
    g.add_node("report", report)
    g.add_edge(START, "classify")
    g.add_edge("classify", "plan")
    g.add_conditional_edges("plan", _next, {"execute": "execute", "report": "report"})
    g.add_conditional_edges("execute", _next, {"execute": "execute", "report": "report"})
    g.add_edge("report", END)
    # Recursion limit backs up the step guard in _tool.
    return g.compile()


_GRAPH = None


async def run_task(user_id: str, request: str, filenames: list[str], session_id: str | None = None,
                   autonomy_mode: str = "assist") -> AgentState:
    global _GRAPH
    _GRAPH = _GRAPH or build_graph()
    state: AgentState = {
        "user_id": user_id, "session_id": session_id or uuid.uuid4().hex[:12], "request": request,
        "filenames": filenames, "autonomy_mode": autonomy_mode, "step_count": 0, "tool_calls": [],
        "tokens_used": 0, "cost_usd": 0.0, "status": "running", "errors": [], "doc_ids": [], "ocr_pages": {},
    }
    start = time.perf_counter()
    with span("agent.task", **{"session.id": state["session_id"], "user.hash": hashlib.sha256(user_id.encode()).hexdigest()[:12]}) as sp:
        try:
            state = await _GRAPH.ainvoke(state, {"recursion_limit": 4 * get_settings().max_steps})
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
