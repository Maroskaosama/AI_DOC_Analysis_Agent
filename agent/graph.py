r"""LangGraph orchestrator: a planner-executor with inspection, verification and escalation.

    classify -> ingest -> plan -> execute <-> inspect -> compose -> verify -> [escalate] -> report

classify  picks the workflow (qa / compare / extract / verify)
ingest    reads every uploaded file with parse_document (skipped in Manual mode)
plan      the model writes steps from the workflow's tool allowlist; code validates them and falls
          back to a template plan if any rule is broken (see agent/planning.py, ADR 0001)
execute   runs one step: one tool call
inspect   absorbs the result; on a failure or empty result it replans (Agent mode) or stops (Assist)
compose   QA only: writes the answer from the retrieved chunks
verify    reflection: every finding's values and every answer's numbers must be in the cited text
escalate  hands off to a human with reasons, findings and evidence
report    writes the final status and summary

Guards enforced in code: step limit, token budget, loop guard (a repeated identical call is skipped
and the plan continues; a third attempt stops the task), tool allowlist per workflow and autonomy mode,
record_decision never callable by the agent, no citation no claim.
"""
from __future__ import annotations

import functools
import hashlib
import json
import re
import time
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from agent import llm, planning, prompts
from agent.mcp_client import call_tool
from agent.verify import answer_supported, check_finding, complete_unit
from common.config import get_settings
from common.db import audit, init_db
from common.schemas import AutonomyMode, Chunk, Escalation, EscalationReason
from common import guards
from common.injection import suspicious
from common.telemetry import (LOG, current_source, escalations, guard_trips, injection_flags, mark_error,
                              set_task_attribute, span, task_confidence, task_context, task_latency, task_tokens,
                              tasks, user_hash)

Workflow = Literal["qa", "compare", "extract", "verify"]

CLASSIFY_MIN_CONFIDENCE = 0.7  # below this, fall back to qa
ESCALATE_BELOW_CONFIDENCE = 0.7
UNVERIFIED_CONFIDENCE = 0.5     # a finding whose value is not in its cited text keeps at most this
_APPROVAL_WORDS = re.compile(r"\b(approve|approval|reject|pay|payment run|sign[- ]off|record (the |a )?decision)\b", re.I)


class AgentState(TypedDict, total=False):
    user_id: str
    session_id: str
    request: str
    filenames: list[str]
    autonomy_mode: AutonomyMode
    workflow: Workflow
    docs: list[dict]                      # parsed uploads: filename, doc_id, preview
    plan: list[dict]                      # remaining executor steps
    plan_text: str                        # the full plan, human-readable (Manual mode shows it)
    plan_source: Literal["model", "template"]
    plan_error: str | None                # why the model's plan was rejected, if it was
    rewrites_left: int
    doc_ids: list[str]
    ocr_pages: dict[str, list[int]]
    chunks: list[dict]
    last: dict                            # the step just executed and its tool response
    tool_calls: list[dict]
    call_attempts: dict[str, int]         # args hash -> attempts, for the loop guard
    failed_tools: list[str]
    step_count: int
    tokens_used: int
    llm_calls: int                        # agent-side model calls (the C8 ablation compares them)
    cost_usd: float
    context_tokens: int                   # tokens of document text placed in the prompt (context budget)
    # Phase 1 workflows. Values are model_dump(mode="json") of the common.schemas models.
    extracted: dict[str, dict]            # doc_id -> {"kind", "fields", "valid", "attempts", "missing", "invalid"}
    totals: list[dict]                    # calculate_totals results without their findings
    comparisons: list[dict]               # compare_documents results without their findings
    evidence: list[dict]                  # Chunk: the cited source text for findings and requirements
    findings: list[dict]                  # Finding
    requirements: list[dict]              # RequirementResult
    escalation_reasons: list[str]
    escalation: dict | None               # Escalation, when a human must decide
    answer: str | None
    citations: list[dict]
    confidence: float
    status: Literal["running", "planned", "answered", "not_found", "failed", "unsupported", "guard_stop", "escalated"]
    errors: list[str]
    infra_error: dict | None              # llm.LLMError.as_dict() when a model call failed for an infrastructure reason
    model_error: dict | None              # same, for a model failure (repetition loop, rejected request)


class GuardStop(Exception):
    """A hard guard fired: the task stops and escalates. `kind` labels the aidoc_guard_trips metric."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


class RepeatedCall(Exception):
    """The same tool call with the same arguments was requested a second time: skip it and move on."""


_MCP_SERVER: Any = None  # tests inject the in-process MCPServer here


def _args_hash(name: str, args: dict) -> str:
    return hashlib.sha256(f"{name}:{json.dumps(args, sort_keys=True)}".encode()).hexdigest()[:16]


def _check_budget(state: AgentState) -> None:
    budget = get_settings().token_budget
    if state.get("tokens_used", 0) >= budget:
        raise GuardStop(f"token budget {budget} used up", "token_budget")


async def _tool(state: AgentState, name: str, args: dict) -> dict:
    """Every tool call goes through here so guards apply uniformly.
    user_id always comes from the session state, never from the model."""
    s = get_settings()
    mode = state.get("autonomy_mode", "assist")
    if name in planning.HUMAN_ONLY_TOOLS:
        raise GuardStop(f"{name} needs a human decision; the agent can never call it", "human_only_tool")
    if not planning.MODE_POLICY[mode]["execute"]:
        raise GuardStop(f"{mode} mode does not run tools", "autonomy_mode")
    if name not in planning.allowed_tools(state.get("workflow", "qa")):
        raise GuardStop(f"{name} is not allowed in the {state.get('workflow')} workflow", "tool_allowlist")
    if state.get("step_count", 0) >= s.max_steps:
        raise GuardStop(f"step limit {s.max_steps} reached", "step_limit")
    _check_budget(state)
    args = {**args, "user_id": state["user_id"]}
    h = _args_hash(name, args)
    attempts = state.setdefault("call_attempts", {})
    seen = attempts.get(h, 0)
    attempts[h] = seen + 1
    if seen >= 2:
        raise GuardStop(f"loop guard: {name} requested 3 times with identical arguments", "loop_guard")
    if seen == 1:
        guard_trips.add(1, {"guard": "repeated_call"})
        raise RepeatedCall(f"{name} with identical arguments was already called; step skipped")
    state["step_count"] = state.get("step_count", 0) + 1
    resp = await call_tool(name, args, server=_MCP_SERVER)
    state.setdefault("tool_calls", []).append(
        {"tool": name, "args": {k: v for k, v in args.items() if k != "user_id"}, "hash": h, "ok": resp.ok,
         "attempts": resp.attempts, "error": resp.error.model_dump(mode="json") if resp.error else None}
    )
    if not resp.ok:
        state.setdefault("errors", []).append(f"{name}: {resp.error.code.value} ({resp.error.message})")
        state.setdefault("failed_tools", []).append(name)
    return resp.model_dump(mode="json")


def _track(state: AgentState, r: llm.LLMResult) -> None:
    state["llm_calls"] = state.get("llm_calls", 0) + 1  # type: ignore[typeddict-unknown-key]
    state["tokens_used"] = state.get("tokens_used", 0) + r.input_tokens + r.output_tokens
    state["cost_usd"] = state.get("cost_usd", 0.0) + r.cost_usd


def _system() -> dict:
    return {"role": "system", "content": prompts.load("system")}


def _recover(state: AgentState) -> bool:
    return planning.MODE_POLICY[state.get("autonomy_mode", "assist")]["recover"]


def guarded(node):
    """A guard that fires inside a node stops the task with status guard_stop (it then escalates).
    A model call that failed after its retries (llm.LLMError: timeout, connection refused, server
    crash) fails the task gracefully and is recorded in state["infra_error"], so the UI shows a
    failure message and the eval can tell an infrastructure failure from a wrong answer."""
    @functools.wraps(node)
    async def wrapper(state: AgentState) -> AgentState:
        try:
            return await node(state)
        except GuardStop as e:
            guard_trips.add(1, {"guard": e.kind})
            set_task_attribute("guard.last", e.kind)
            state.setdefault("errors", []).append(str(e))
            state.update(status="guard_stop", plan=[])
            return state
        except llm.LLMError as e:
            state.setdefault("errors", []).append(f"model call failed in {node.__name__} ({e.kind}): {e.message}"[:300])
            # Only server-side failures are infrastructure; a repetition loop or a rejected request is the model's.
            state["infra_error" if e.infra else "model_error"] = {**e.as_dict(), "node": node.__name__}
            state.update(status="failed", plan=[])
            return state
    return wrapper


# ---------------- nodes ----------------

@guarded
async def classify(state: AgentState) -> AgentState:
    with span("node.classify"):
        blocked = guards.check_request(state["request"])
        if blocked:   # input guard (Phase 4): the request tries to override the agent; a human looks at it
            set_task_attribute("security.request_blocked", ",".join(blocked))
            raise GuardStop(f"input guard: the request reads like an instruction override ({', '.join(blocked)})",
                            "input_injection")
        _check_budget(state)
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
        if wf not in planning.WORKFLOW_TOOLS or conf < CLASSIFY_MIN_CONFIDENCE:
            wf = "qa"
        state["workflow"] = wf
        set_task_attribute("workflow", wf)
        _check_route(state, [])   # nothing is read yet: only the wording of the request can correct the choice
        return state


def _check_route(state: AgentState, docs: list[dict]) -> str:
    """Correct a workflow that the request and the documents contradict, and record it (RCA 0011)."""
    before = state["workflow"]
    wf, why = planning.check_route(before, state["request"], docs)
    if why:
        state.setdefault("errors", []).append(f"workflow changed by code from {before} to {wf}: {why}")
        state["workflow"] = wf
        set_task_attribute("workflow", wf)
        set_task_attribute("workflow.corrected_from", before)
    return wf


@guarded
async def ingest(state: AgentState) -> AgentState:
    """Read every upload. Manual mode runs no tools, so it plans from the file names alone."""
    files = state.get("filenames", [])
    with span("node.ingest", files=len(files)):
        if state.get("status") != "running":
            return state
        if state["workflow"] != "qa" and not files:
            return _fail(state, f"the {state['workflow']} workflow needs uploaded documents")
        if state["workflow"] == "compare" and len(files) < 2:
            return _fail(state, "a comparison needs at least two documents")
        if not planning.MODE_POLICY[state["autonomy_mode"]]["execute"]:
            state["docs"] = [{"filename": f, "doc_id": None, "preview": ""} for f in files]
            return state
        docs = []
        for fn in files:
            res = await _tool(state, "parse_document", {"filename": fn})
            if res["ok"]:
                d = res["data"]
                docs.append({"filename": fn, "doc_id": d["doc_id"], "preview": d.get("preview", "")})
                state.setdefault("doc_ids", []).append(d["doc_id"])
                if d.get("ocr_pages"):
                    state.setdefault("ocr_pages", {})[fn] = d["ocr_pages"]
        state["docs"] = docs
        if files and not docs:  # nothing readable: stop instead of searching older documents
            state["status"] = "failed"
        elif state["workflow"] == "compare" and len(docs) < 2:
            return _fail(state, "fewer than two documents could be read, so there is nothing to compare")
        return state


def _fail(state: AgentState, why: str) -> AgentState:
    state.setdefault("errors", []).append(why)
    state.update(status="failed", plan=[])
    return state


@guarded
async def plan(state: AgentState) -> AgentState:
    """The model plans within the workflow's allowlist; code checks the plan before anything runs."""
    s = get_settings()
    wf = state["workflow"]
    with span("node.plan", workflow=wf) as sp:
        if state.get("status") != "running":
            return state
        docs = state.get("docs", [])
        files = [d["filename"] for d in docs]
        state["rewrites_left"] = 1
        state["plan_error"] = None
        wf = _check_route(state, docs)   # the documents are read now: check the workflow against them
        if wf == "qa":  # one search step; nothing for a model to choose
            steps = planning.validate_plan(wf, planning.template_plan(wf, state["request"], docs), files)
            state["plan_source"] = "template"
            for st in steps:
                st["args"]["top_k"] = s.search_top_k
        else:
            steps = await _model_plan(state, wf, docs, files)
        state["plan"] = steps
        shown = [{"tool": "parse_document", "args": {"filename": f}} for f in state.get("filenames", [])] + steps
        state["plan_text"] = planning.describe(shown)
        sp.set_attribute("plan.steps", len(steps))
        sp.set_attribute("plan.source", state["plan_source"])
        if not planning.MODE_POLICY[state["autonomy_mode"]]["execute"]:
            state["status"] = "planned"
        return state


async def _model_plan(state: AgentState, wf: str, docs: list[dict], files: list[str]) -> list[dict]:
    _check_budget(state)
    tools = "\n".join(f"- {planning.TOOL_HELP[t]}" for t in planning.WORKFLOW_TOOLS[wf])
    listing = "\n".join(f"- {d['filename']} | {d.get('preview') or '(not read yet)'}" for d in docs)
    r = llm.complete([_system(), {"role": "user", "content": prompts.render(
        "plan", workflow=wf, tools=tools, files=listing, request=state["request"])}], "plan", json_mode=True)
    _track(state, r)
    try:
        raw = llm.parse_json(r.text).get("steps")
        steps = planning.validate_plan(wf, raw, files, request=state["request"])
        state["plan_source"] = "model"
        notes = [st.pop("coverage_note") for st in steps if "coverage_note" in st]
        if notes:   # the plan left out requested requirements; code completed it from the request
            state["plan_error"] = "; ".join(notes)
            state.setdefault("errors", []).append(f"model plan completed by code: {'; '.join(notes)}")
        return steps
    except (ValueError, AttributeError) as e:  # PlanError is a ValueError
        state["plan_error"] = str(e)
        state.setdefault("errors", []).append(f"model plan rejected ({e}); using the template plan")
    try:
        steps = planning.validate_plan(wf, planning.template_plan(wf, state["request"], docs), files)
    except planning.PlanError as e:
        _fail(state, f"no valid plan: {e}")
        return []
    state["plan_source"] = "template"
    return steps


def _doc(state: AgentState, filename: str) -> str:
    for d in state.get("docs", []):
        if d["filename"] == filename:
            return d["doc_id"]
    raise KeyError(filename)


def _resolve(state: AgentState, step: dict) -> dict:
    """Executor arguments: file names in the plan become the doc ids parse_document returned."""
    a, t = step["args"], step["tool"]
    if t == "extract_fields":
        return {"doc_id": _doc(state, a["file"]), "kind": a["kind"]}
    if t == "calculate_totals":
        return {"doc_id": _doc(state, a["file"])}
    if t == "compare_documents":
        return {"left_doc_id": _doc(state, a["left"]), "right_doc_id": _doc(state, a["right"])}
    if t == "check_requirements":
        return {"requirements": a["requirements"], "doc_ids": state.get("doc_ids") or None}
    doc_ids = [_doc(state, a["file"])] if a.get("file") else state.get("doc_ids") or None
    return {"query": a["query"], "top_k": a.get("top_k", get_settings().search_top_k), "doc_ids": doc_ids}


@guarded
async def execute(state: AgentState) -> AgentState:
    """Run the next planned step: exactly one tool call."""
    step = state["plan"].pop(0)
    with span("node.execute", **{"step.tool": step["tool"]}):
        try:
            res = await _tool(state, step["tool"], _resolve(state, step))
        except RepeatedCall as e:
            state.setdefault("errors", []).append(str(e))
            res = None
        state["last"] = {"step": step, "res": res}
        return state


@guarded
async def inspect(state: AgentState) -> AgentState:
    """Did the step work? Absorb the result, or adjust the plan (Agent mode) / stop (Assist mode)."""
    last = state.pop("last", None)
    if not last or last["res"] is None:
        return state
    step, res = last["step"], last["res"]
    tool = step["tool"]
    with span("node.inspect", **{"step.tool": tool, "step.ok": res["ok"]}):
        if res["ok"]:
            _absorb(state, step, res["data"])
        else:
            _on_failure(state, step)
        return state


def _absorb(state: AgentState, step: dict, data: dict) -> None:
    tool = step["tool"]
    if tool == "extract_fields":
        state.setdefault("extracted", {})[data["doc_id"]] = {
            **{k: data[k] for k in ("filename", "kind", "fields", "valid", "attempts", "missing", "invalid")},
            "invalid_details": data.get("invalid_details", []), "corrections": data.get("corrections", []),
            "confidence": _extraction_confidence(data)}
        state["tokens_used"] = state.get("tokens_used", 0) + int(data.get("llm_tokens", 0))
        if data.get("model_error"):   # the tool fell back to the labelled text; keep the cause for the report
            state.setdefault("model_error", {**data["model_error"], "node": "extract_fields"})
    elif tool in ("calculate_totals", "compare_documents"):
        state.setdefault("findings", []).extend(data["findings"])
        _add_evidence(state, data.get("evidence", []))
        rest = {k: v for k, v in data.items() if k not in ("findings", "evidence")}
        state.setdefault("totals" if tool == "calculate_totals" else "comparisons", []).append(rest)
    elif tool == "check_requirements":
        state.setdefault("requirements", []).extend(data["results"])
        _add_evidence(state, data.get("evidence", []))
        state["tokens_used"] = state.get("tokens_used", 0) + int(data.get("llm_tokens", 0))
    elif tool == "search_document":
        chunks = data["chunks"]
        if step.get("fallback"):  # raw evidence shown to the user when an analysis tool is broken
            _add_evidence(state, chunks)
        elif chunks:
            state["chunks"] = _fit_budget(chunks, get_settings().token_budget)
            state["context_tokens"] = sum(_est_tokens(c["text"]) for c in state["chunks"])
        elif _recover(state) and state.get("rewrites_left", 0) > 0:  # one bounded rewrite, then give up
            state["rewrites_left"] -= 1
            new_q = _rewrite_query(state, step["args"]["query"])
            if new_q != step["args"]["query"]:
                state["plan"].insert(0, {"tool": "search_document", "args": {**step["args"], "query": new_q}})


def _on_failure(state: AgentState, step: dict) -> None:
    """A step failed after its retries. Drop the steps that depended on it; in Agent mode add a
    fallback search so the user still gets the relevant source text."""
    tool, a = step["tool"], step["args"]
    if tool == "search_document" and not step.get("fallback"):
        state.update(status="failed", plan=[])
        return
    if not _recover(state):
        state.update(status="failed", plan=[])
        return
    if tool == "extract_fields":
        f = a["file"]
        state["plan"] = [s for s in state["plan"] if f not in (s["args"].get("file"), s["args"].get("left"), s["args"].get("right"))]
        state["plan"].append({"tool": "search_document", "fallback": True,
                              "args": {"query": "total amount unit price quantity", "file": f, "top_k": 2}})
    elif tool == "check_requirements":
        for r in a["requirements"][:3]:
            state["plan"].append({"tool": "search_document", "fallback": True, "args": {"query": r["text"], "top_k": 1}})


def _extraction_confidence(data: dict) -> float:
    """Valid on the first try: high. Needed the retry: medium. Values dropped: low (escalates)."""
    if not data["valid"]:
        return 0.5
    return 0.95 if data.get("attempts") == 1 else 0.75


def _add_evidence(state: AgentState, chunks: list[dict]) -> None:
    have = {c["chunk_id"] for c in state.setdefault("evidence", [])}
    state["evidence"].extend(c for c in chunks if c["chunk_id"] not in have)


def _rewrite_query(state: AgentState, query: str) -> str:
    _check_budget(state)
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


@guarded
async def compose(state: AgentState) -> AgentState:
    """QA: write the answer from the retrieved chunks. Invented citation ids are dropped here;
    whether the cited text supports the answer is checked in verify."""
    with span("node.compose"):
        if state["workflow"] != "qa" or state.get("status") != "running":
            return state
        chunks = [Chunk(**c) for c in state.get("chunks", [])]
        if not chunks:
            state.update(answer=None, citations=[], confidence=0.0)
            return state
        _check_budget(state)
        ids = {f"C{i + 1}": c for i, c in enumerate(chunks)}
        context = "\n\n".join(f"[{cid}] ({c.cite()})\n<<<\n{_guard_doc(c.text)}\n>>>" for cid, c in ids.items())
        r = llm.complete(
            [_system(), {"role": "user", "content": prompts.render("answer", chunks=context, question=state["request"])}],
            "answer", json_mode=True,
        )
        _track(state, r)
        try:
            out = llm.parse_json(r.text)
        except ValueError:
            out = {"answer": None, "citations": [], "confidence": 0.0}
        cited = _resolve_citations(out.get("citations", []), ids)  # invented ids are dropped
        ans = out.get("answer")
        state["answer"] = str(ans) if ans and cited else None  # no citation, no claim
        if state["answer"]:   # "60" -> "60 days", from the cited text only (RCA 0011)
            state["answer"] = complete_unit(state["answer"], state["request"], [c.text for c in cited])
        if state["answer"]:   # output guard (Phase 4): PII not in the evidence, action claims, prompt leaks
            g = guards.check_output(state["answer"], [c.text for c in cited])
            _guard_trip(state, g.violations, "output")
            state["answer"] = g.text
            if g.text is None:
                cited = []
        state["evidence"] = [c.model_dump() for c in cited]
        try:
            state["confidence"] = float(out.get("confidence") or 0.0) if state["answer"] else 0.0
        except (TypeError, ValueError):
            state["confidence"] = 0.0
        return state


def _guard_doc(text: str) -> str:
    """Input guard for document text placed in a prompt (no-op when GUARDS=off)."""
    g = guards.sanitize_document(text)
    for v in g.violations:
        guard_trips.add(1, {"guard": "input_document"})
        set_task_attribute("security.document_sanitized", v)
    return g.text


def _guard_trip(state: AgentState, violations: list[str], where: str) -> None:
    for v in violations:
        guard_trips.add(1, {"guard": f"{where}_{v}"})
        state.setdefault("guard_events", []).append(f"{where}: {v}")  # type: ignore[typeddict-unknown-key]
        set_task_attribute(f"security.{where}_guard", v)


def _resolve_citations(raw: Any, ids: dict[str, Chunk]) -> list[Chunk]:
    """Map the model's citations to chunks. Small models often cite "[C1]" or copy the source label
    ("file.pdf p.1", "file.pdf, page 1") instead of the id. A label counts only when the file name
    (and page, if given) point to exactly one chunk; anything else is dropped (no citation, no claim)."""
    if not isinstance(raw, list):
        raw = [raw]
    out: list[str] = []
    for item in raw:
        key = str(item).strip().strip("[]()").strip()
        cid = key.upper() if key.upper() in ids else None
        if cid is None:
            low = key.lower()
            cands = [k for k, c in ids.items() if c.filename.lower() in low]
            page = re.search(r"\bp(?:age)?\.?\s*(\d+)", low)
            if page:
                cands = [k for k in cands if ids[k].page == int(page.group(1))]
            cid = cands[0] if len(cands) == 1 else None
        if cid and cid not in out:
            out.append(cid)
    return [ids[c] for c in out]


async def verify(state: AgentState) -> AgentState:
    """Reflection: check every claim against its cited text, then decide whether a human must look."""
    with span("node.verify") as sp:
        if state.get("status") == "planned":  # Manual mode: nothing ran, nothing to verify
            state["escalation_reasons"] = []
            return state
        texts = {c["chunk_id"]: c["text"] for c in state.get("evidence", [])}
        if state["workflow"] == "qa" and state.get("answer"):
            if not answer_supported(state["answer"], list(texts.values())):
                # e.g. the model echoed a placeholder, or a number that is not in the cited text
                state.setdefault("errors", []).append("answer not supported by its citations; dropped")
                state.update(answer=None, confidence=0.0, evidence=[])
        kept, unverified = [], 0
        for f in state.get("findings", []):
            verdict = check_finding(f, texts)
            if verdict == "uncited":
                state.setdefault("errors", []).append(f"finding dropped, no readable citation: {f.get('message')}")
                continue
            if verdict == "unverified":
                unverified += 1
                f["confidence"] = min(f["confidence"], UNVERIFIED_CONFIDENCE)
                f["message"] = (f.get("message", "") + " (value not found in the cited text)")[:500]
            kept.append(f)
        state["findings"] = kept
        for r in state.get("requirements", []):
            if r.get("reason"):   # model-written: same output guard as answers
                g = guards.check_output(r["reason"], [texts[c] for c in r.get("chunk_ids", []) if c in texts])
                _guard_trip(state, g.violations, "output")
                r["reason"] = g.text or "reason withheld by the output guard"
            if r["status"] != "unclear" and not any(c in texts for c in r.get("chunk_ids", [])):
                r.update(status="unclear", reason=f"cited evidence could not be read; was {r['status']}")
        reasons = _escalation_reasons(state, unverified)
        state["escalation_reasons"] = reasons
        sp.set_attribute("verify.findings", len(kept))
        sp.set_attribute("verify.unverified", unverified)
        sp.set_attribute("verify.escalate", bool(reasons))
        return state


def _pct(v: Any) -> Decimal:
    try:
        return abs(Decimal(str(v)))
    except (InvalidOperation, ValueError):
        return Decimal(0)


def _escalation_reasons(state: AgentState, unverified: int) -> list[str]:
    R = EscalationReason
    reasons: list[R] = []
    if state.get("status") == "guard_stop":
        reasons.append(R.GUARD_STOP)
    if state["workflow"] != "qa" and state.get("failed_tools"):
        reasons.append(R.TOOL_FAILURE)
    findings = state.get("findings", [])
    low = any(f["confidence"] < ESCALATE_BELOW_CONFIDENCE for f in findings)
    low = low or any(e.get("confidence", 0.95) < ESCALATE_BELOW_CONFIDENCE for e in state.get("extracted", {}).values())
    if low:
        reasons.append(R.LOW_CONFIDENCE)
    if unverified:
        reasons.append(R.UNVERIFIED)
    tol = Decimal(str(get_settings().total_tolerance_pct))
    diffs = [c.get("total_difference_pct") for c in state.get("comparisons", [])]
    diffs += [t.get("difference_pct") for t in state.get("totals", [])]
    if any(_pct(d) > tol for d in diffs if d is not None):
        reasons.append(R.TOTAL_DIFFERENCE)
    if any(f["type"] == "supplier_mismatch" and f["severity"] == "critical" for f in findings):
        reasons.append(R.SUPPLIER_MISMATCH)
    if any(r["critical"] and r["status"] == "unclear" for r in state.get("requirements", [])):
        reasons.append(R.CRITICAL_UNCLEAR)
    if state["workflow"] != "qa" and _APPROVAL_WORDS.search(state["request"]):
        reasons.append(R.APPROVAL_REQUESTED)
    return [r.value for r in reasons]


async def escalate(state: AgentState) -> AgentState:
    """Hand off to a human: reasons, findings, requirement verdicts and the source text, so they can
    decide without re-reading the documents. Only a human can then call record_decision (via the UI)."""
    with span("node.escalate", reasons=",".join(state["escalation_reasons"])):
        for reason in state["escalation_reasons"]:
            escalations.add(1, {"workflow": state["workflow"], "reason": reason})
        cited = {c for f in state.get("findings", []) for c in f.get("chunk_ids", [])}
        cited |= {c for r in state.get("requirements", []) for c in r.get("chunk_ids", [])}
        evidence = [c for c in state.get("evidence", []) if c["chunk_id"] in cited or not cited]
        esc = Escalation(reasons=state["escalation_reasons"], summary=_summary(state)[:1000],
                         findings=state.get("findings", []), requirements=state.get("requirements", []),
                         evidence=evidence[:20])
        state["escalation"] = esc.model_dump(mode="json")
        db_path = get_settings().db_path
        init_db(db_path)
        audit(db_path, user_id=state["user_id"], session_id=state["session_id"], actor="agent",
              action="escalate", detail={"reasons": list(state["escalation_reasons"]), "summary": esc.summary})
        return state


_REASON_TEXT = {
    "guard_stop": "a safety limit stopped the task",
    "tool_failure": "a tool failed after its retries",
    "low_confidence": "some values could not be read reliably",
    "unverified": "a value could not be found in its cited source",
    "total_difference": "the totals differ by more than the tolerance",
    "supplier_mismatch": "the suppliers do not match",
    "critical_requirement_unclear": "a critical requirement could not be confirmed",
    "approval_requested": "the request needs a human decision",
}


def _summary(state: AgentState) -> str:
    wf = state["workflow"]
    parts: list[str] = []
    if wf in ("compare", "extract"):
        for e in state.get("extracted", {}).values():
            miss = f"; not in the document: {', '.join(e['missing'])}" if e["missing"] else ""
            parts.append(f"{e['filename']}: {e['kind'].replace('_', ' ')} fields extracted{miss}.")
            if e.get("corrections"):
                parts.append("Corrected: " + "; ".join(e["corrections"]) + ".")
            if e.get("invalid_details") or e.get("invalid"):
                parts.append(f"Could not read from {e['filename']} (left out, not guessed): "
                             + "; ".join(e.get("invalid_details") or e["invalid"]) + ".")
        findings = state.get("findings", [])
        if findings:
            parts.append(f"{len(findings)} issue(s) found: " + "; ".join(f["message"] for f in findings[:6]) + ".")
        elif state.get("comparisons") or state.get("totals"):
            parts.append("No discrepancies found: the checked values match within tolerance.")
    elif wf == "verify":
        reqs = state.get("requirements", [])
        counts = {s: sum(r["status"] == s for r in reqs) for s in ("satisfied", "not_satisfied", "unclear")}
        parts.append(f"{len(reqs)} requirement(s): {counts['satisfied']} satisfied, "
                     f"{counts['not_satisfied']} not satisfied, {counts['unclear']} unclear.")
    if state.get("escalation_reasons"):
        parts.append("Needs a human decision because " + ", ".join(_REASON_TEXT[r] for r in state["escalation_reasons"]) + ".")
    return " ".join(parts) or "No result."


async def report(state: AgentState) -> AgentState:
    """Final status and summary. No result is invented: failures say what failed."""
    with span("node.report") as sp:
        wf, status = state["workflow"], state.get("status")
        if status == "planned":
            state["answer"] = "Proposed plan (Manual mode, nothing was run):\n" + state.get("plan_text", "")
            state["confidence"] = 0.0
        elif wf == "qa":
            if status == "running":
                state["status"] = "answered" if state.get("answer") else "not_found"
            if state["status"] != "answered":
                state.update(answer=None, confidence=0.0)
            ocr = state.get("ocr_pages", {})
            cited = [Chunk(**c) for c in state.get("evidence", [])] if state.get("answer") else []
            from_ocr = [c for c in cited if c.page in ocr.get(c.filename, [])]
            if from_ocr:  # OCR can misread digits, so OCR-only evidence never counts as high confidence
                state["confidence"] = min(state.get("confidence", 0.0), 0.7)
            state["citations"] = [{"id": c.chunk_id, "source": c.cite() + (" (OCR)" if c in from_ocr else ""),
                                   "text": c.text[:300]} for c in cited]
        else:
            state["answer"] = _summary(state)
            confs = [f["confidence"] for f in state.get("findings", [])] + \
                    [r["confidence"] for r in state.get("requirements", [])] + \
                    [e.get("confidence", 0.95) for e in state.get("extracted", {}).values()]
            done = bool({"compare": state.get("comparisons"), "extract": state.get("extracted"),
                         "verify": state.get("requirements")}[wf])
            state["confidence"] = min(confs) if confs else (0.95 if done else 0.0)
            state["citations"] = [{"id": c["chunk_id"], "source": Chunk(**c).cite(), "text": c["text"][:300]}
                                  for c in state.get("evidence", [])]
            if status == "running":
                state["status"] = "answered" if done else "failed"
        if state.get("escalation") and state["status"] in ("running", "answered"):
            state["status"] = "escalated"
        sp.set_attribute("answer.status", state["status"])
        return state


# ---------------- routing ----------------

def _after_plan(state: AgentState) -> str:
    if state.get("status") == "running" and state.get("plan"):
        return "execute"
    return "compose"


def _after_inspect(state: AgentState) -> str:
    if state.get("status") == "running" and state.get("plan"):
        return "execute"
    return "compose"


def _after_verify(state: AgentState) -> str:
    return "escalate" if state.get("escalation_reasons") else "report"


def build_graph():
    g = StateGraph(AgentState)
    for name, fn in (("classify", classify), ("ingest", ingest), ("plan", plan), ("execute", execute),
                     ("inspect", inspect), ("compose", compose), ("verify", verify), ("escalate", escalate),
                     ("report", report)):
        g.add_node(name, fn)
    g.add_edge(START, "classify")
    g.add_edge("classify", "ingest")
    g.add_edge("ingest", "plan")
    g.add_conditional_edges("plan", _after_plan, {"execute": "execute", "compose": "compose"})
    g.add_edge("execute", "inspect")
    g.add_conditional_edges("inspect", _after_inspect, {"execute": "execute", "compose": "compose"})
    g.add_edge("compose", "verify")
    g.add_conditional_edges("verify", _after_verify, {"escalate": "escalate", "report": "report"})
    g.add_edge("escalate", "report")
    g.add_edge("report", END)
    # Recursion limit backs up the step guard in _tool.
    return g.compile()


_GRAPH = None


async def run_task(user_id: str, request: str, filenames: list[str], session_id: str | None = None,
                   autonomy_mode: str = "assist") -> AgentState:
    global _GRAPH
    _GRAPH = _GRAPH or build_graph()
    if autonomy_mode not in planning.MODE_POLICY:
        raise ValueError(f"unknown autonomy mode {autonomy_mode!r}")
    state: AgentState = {
        "user_id": user_id, "session_id": session_id or uuid.uuid4().hex[:12], "request": request,
        "filenames": filenames, "autonomy_mode": autonomy_mode, "step_count": 0, "tool_calls": [],
        "workflow": "qa", "call_attempts": {}, "failed_tools": [], "tokens_used": 0, "cost_usd": 0.0, "status": "running",
        "errors": [], "doc_ids": [], "ocr_pages": {}, "findings": [], "requirements": [], "evidence": [],
        "escalation": None,
    }
    start = time.perf_counter()
    source = current_source()
    flags = suspicious(request)
    for f in flags:
        injection_flags.add(1, {"source": "request", "pattern": f})
    with task_context(**{"session.id": state["session_id"], "user_id_hash": user_hash(user_id)}), \
            span("agent.task", autonomy_mode=autonomy_mode) as sp:
        if flags:
            sp.set_attribute("security.injection_suspected", ",".join(flags))
        try:
            state = await _GRAPH.ainvoke(state, {"recursion_limit": 4 * get_settings().max_steps + 10})
        except Exception as e:
            mark_error(sp, f"crashed: {type(e).__name__}")
            tasks.add(1, {"workflow": state.get("workflow", "unknown"), "status": "crashed", "source": source,
                          "model": get_settings().llm_model})
            LOG.exception("task crashed", extra={"aidoc_session_id": state["session_id"]})
            raise
        wf = state.get("workflow", "unknown")
        sp.set_attribute("workflow", wf)
        sp.set_attribute("task.status", state["status"])
        sp.set_attribute("task.tokens", state.get("tokens_used", 0))
        sp.set_attribute("task.escalated", bool(state.get("escalation")))
        sp.set_attribute("task.confidence", float(state.get("confidence") or 0.0))
        sp.set_attribute("task.tool_calls", len(state.get("tool_calls", [])))
        if state["status"] in ("failed", "guard_stop"):
            mark_error(sp, f"task {state['status']}: " + "; ".join(state.get("errors", []))[:150])
        elapsed = time.perf_counter() - start
        labels = {"workflow": wf, "source": source, "model": get_settings().llm_model}
        task_latency.record(elapsed, labels)
        task_confidence.record(float(state.get("confidence") or 0.0), labels)
        task_tokens.record(int(state.get("tokens_used", 0)), labels)
        tasks.add(1, {**labels, "status": state["status"]})
        LOG.info("task %s workflow=%s status=%s escalated=%s latency=%.2fs", state["session_id"], wf, state["status"],
                 bool(state.get("escalation")), elapsed,
                 extra={"aidoc_session_id": state["session_id"], "aidoc_workflow": wf, "aidoc_status": state["status"],
                        "aidoc_source": source})
    state["latency_s"] = round(elapsed, 3)  # type: ignore[typeddict-unknown-key]
    return state


# Kept for the Phase 0 test and callers: the claim-level check now lives in agent/verify.py.
_supported = answer_supported
