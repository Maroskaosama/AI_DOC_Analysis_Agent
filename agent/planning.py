"""Planning rules for the planner-executor: which tools each workflow may use, what each autonomy
mode may do, and the code that checks a model-written plan before anything runs.

Hierarchical tool selection: classify picks the workflow, then the planner chooses steps only
from that workflow's allowlist. A plan that breaks a rule is rejected and the deterministic
template plan is used instead (recorded as plan_source="template"), so a weak plan never runs.
"""
from __future__ import annotations

import re
from typing import Any, get_args

from common.schemas import DocumentKind

MAX_PLAN_STEPS = 8
MAX_REQUIREMENTS = 10

# parse_document runs in the ingest node for every workflow. search_document is the fallback
# tool when an analysis tool is broken. record_decision is in no workflow: only a human can trigger it.
WORKFLOW_TOOLS: dict[str, tuple[str, ...]] = {
    "qa": ("search_document",),
    "compare": ("extract_fields", "calculate_totals", "compare_documents", "search_document"),
    "extract": ("extract_fields", "calculate_totals", "search_document"),
    "verify": ("check_requirements", "search_document"),
}
REQUIRED_TOOL = {"qa": "search_document", "compare": "compare_documents", "extract": "extract_fields",
                 "verify": "check_requirements"}
HUMAN_ONLY_TOOLS = frozenset({"record_decision"})

# Autonomy modes, enforced by the graph (not by prompts):
#   manual: plan only, no tool runs
#   assist: runs the plan's tools; on a failure or empty result it stops and hands back (no self-recovery)
#   agent:  runs the plan and recovers on its own (replan, fallback tool, query rewrite)
# In every mode the agent may only propose a decision; record_decision needs a human approval token.
MODE_POLICY: dict[str, dict[str, bool]] = {
    "manual": {"execute": False, "recover": False},
    "assist": {"execute": True, "recover": False},
    "agent": {"execute": True, "recover": True},
}

KINDS: tuple[str, ...] = get_args(DocumentKind)

TOOL_HELP = {
    "extract_fields": '{"tool": "extract_fields", "file": "<file>", "kind": "invoice|purchase_order|delivery_receipt"}',
    "calculate_totals": '{"tool": "calculate_totals", "file": "<file>"}  (after extract_fields on that file)',
    "compare_documents": '{"tool": "compare_documents", "left": "<invoice file>", "right": "<PO or receipt file>"}'
                         "  (after extract_fields on both)",
    "check_requirements": '{"tool": "check_requirements", "requirements": [{"text": "...", "critical": true}]}',
    "search_document": '{"tool": "search_document", "query": "..."}',
}


class PlanError(ValueError):
    pass


def allowed_tools(workflow: str) -> set[str]:
    return {"parse_document", *WORKFLOW_TOOLS.get(workflow, ())}


def guess_kind(filename: str, preview: str = "") -> str:
    """Document kind from its heading first, then its file name. The template planner uses this;
    the model planner sees the same preview and decides itself."""
    head = preview[:60].lower()
    for kind, words in (("purchase_order", ("purchase order",)),
                        ("delivery_receipt", ("delivery", "receipt", "goods received")),
                        ("invoice", ("invoice",))):
        if any(w in head for w in words):
            return kind
    name = filename.lower()
    if re.match(r"(po|purchase)[\W_\d]", name) or "purchase" in name:
        return "purchase_order"
    if re.search(r"receipt|grn|delivery", name):
        return "delivery_receipt"
    return "invoice"


_OPEN_QUESTION = re.compile(r"^\W*(?:(?:within|by|on|in|for|to|from)\s+)?(?:what|when|who|whom|where|which|how)\b", re.I)
_COMPARE_WORDS = re.compile(r"\b(?:match(?:es|ed)?|against|compare[ds]?|differ(?:s|ent|ences?)?|discrepanc(?:y|ies))\b", re.I)


def _heading_kind(doc: dict) -> str | None:
    """Kind stated by the document's own heading, or by its file name when nothing was read yet. None when neither
    says it (a contract, a letter), unlike guess_kind, which must always return a kind."""
    head = doc.get("preview", "")[:60].lower()
    for kind, words in (("purchase_order", ("purchase order",)),
                        ("delivery_receipt", ("delivery receipt", "delivery note", "goods received")),
                        ("invoice", ("invoice",))):
        if any(w in head for w in words):
            return kind
    if head:
        return None
    name = doc["filename"].lower()
    if re.search(r"(?:^|[\W_\d])inv(?:oice)?[\W_\d]", name):
        return "invoice"
    kind = guess_kind(name)
    return kind if kind != "invoice" else None


def check_route(workflow: str, request: str, docs: list[dict]) -> tuple[str, str | None]:
    """Second look at the workflow the model chose, now that the documents have been read (RCA 0011).
    Changes it only when the request and the documents contradict the choice; otherwise the model decides.
    Returns (workflow, note) with note None when nothing changed."""
    if workflow not in ("verify", "qa") or ":" in request:   # a listed requirement check, or already compare/extract
        return workflow, None
    if _OPEN_QUESTION.match(request):
        if workflow == "verify":
            return "qa", "the request is an open question and lists no requirement"
        return workflow, None
    kinds = {_heading_kind(d) for d in docs}
    if "invoice" in kinds and kinds & {"purchase_order", "delivery_receipt"} and _COMPARE_WORDS.search(request):
        return "compare", "the request compares an invoice with an order or receipt and lists no requirement"
    return workflow, None


def parse_requirements(request: str) -> list[dict]:
    """Requirements listed in the request: after the first colon, one per line, bullet or semicolon."""
    body = request.split(":", 1)[1] if ":" in request else request
    parts = [p.strip(" -*•\t.") for p in re.split(r"[\n;]|\s\d+[.)]\s", body)]
    reqs = [{"text": p[:500], "critical": bool(re.search(r"\b(must|critical|required|mandatory)\b", p, re.I))}
            for p in parts if len(p) >= 3]
    return reqs[:MAX_REQUIREMENTS]


def template_plan(workflow: str, request: str, docs: list[dict]) -> list[dict]:
    """Deterministic plan used when the model's plan is invalid (and as the fake model's plan)."""
    kinds = {d["filename"]: d.get("kind") or guess_kind(d["filename"], d.get("preview", "")) for d in docs}
    files = list(kinds)
    if workflow == "qa":
        return [{"tool": "search_document", "query": request}]
    if workflow == "verify":
        return [{"tool": "check_requirements", "requirements": parse_requirements(request)}]
    steps: list[dict] = [{"tool": "extract_fields", "file": f, "kind": kinds[f]} for f in files]
    invoices = [f for f in files if kinds[f] == "invoice"]
    steps += [{"tool": "calculate_totals", "file": f} for f in (invoices or files[:1])]
    if workflow == "compare":
        others = [f for f in files if f not in invoices]
        if invoices and others:
            steps += [{"tool": "compare_documents", "left": invoices[0], "right": o} for o in others]
        elif len(files) >= 2:
            steps += [{"tool": "compare_documents", "left": files[0], "right": f} for f in files[1:]]
    return steps[:MAX_PLAN_STEPS]


def _file(step: dict, key: str, files: list[str]) -> str:
    f = step.get(key)
    if f not in files:
        raise PlanError(f"{step.get('tool')}: unknown file {f!r}")
    return f


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _overlap(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


def cover_requirements(planned: list[dict], request: str) -> tuple[list[dict], str | None]:
    """Requirement completeness. When the request lists two or more requirements (after a colon, separated by
    ";", new lines or numbers), the check covers exactly those, in the user's own words: a planned requirement
    that matches one keeps its critical flag, a listed one the plan left out is added, and a planned one that
    matches nothing (a merged or invented requirement) is dropped. A request without such a list is left to
    the model. Returns (requirements, note) with note None when the plan was already complete."""
    asked = parse_requirements(request)
    if len(asked) < 2:
        return planned, None
    out, used, missing = [], set(), 0
    for a in asked:
        best = max((i for i in range(len(planned)) if i not in used),
                   key=lambda i: _overlap(a["text"], planned[i]["text"]), default=None)
        if best is not None and _overlap(a["text"], planned[best]["text"]) >= 0.5:
            used.add(best)
            out.append({"text": a["text"], "critical": a["critical"] or planned[best]["critical"]})
        else:
            missing += 1
            out.append(a)
    extra = len(planned) - len(used)
    if not missing and not extra:
        return out, None
    note = f"the plan covered {len(asked) - missing} of {len(asked)} requested requirements"
    if missing:
        note += f"; {missing} added from the request"
    if extra:
        note += f"; {extra} that matched no requested requirement dropped"
    return out, note


def validate_plan(workflow: str, raw: Any, files: list[str], request: str | None = None) -> list[dict]:
    """Check a plan against the workflow's rules and turn it into executor steps.
    Raises PlanError with the first broken rule. With the request, requirement checks are completed to cover
    every requirement the user listed (cover_requirements)."""
    if not isinstance(raw, list) or not raw:
        raise PlanError("plan must be a non-empty list of steps")
    if len(raw) > MAX_PLAN_STEPS:
        raise PlanError(f"plan has {len(raw)} steps; the limit is {MAX_PLAN_STEPS}")
    allowed = WORKFLOW_TOOLS[workflow]
    extracted: set[str] = set()
    steps: list[dict] = []
    for step in raw:
        if not isinstance(step, dict):
            raise PlanError("each step must be an object")
        tool = step.get("tool")
        if tool in HUMAN_ONLY_TOOLS:
            raise PlanError(f"{tool} needs a human decision and can never be planned")
        if tool not in allowed:
            raise PlanError(f"{tool!r} is not allowed in the {workflow} workflow")
        if tool == "extract_fields":
            f = _file(step, "file", files)
            if step.get("kind") not in KINDS:
                raise PlanError(f"extract_fields: kind must be one of {KINDS}")
            extracted.add(f)
            args = {"file": f, "kind": step["kind"]}
        elif tool == "calculate_totals":
            f = _file(step, "file", files)
            if f not in extracted:
                raise PlanError(f"calculate_totals on {f} needs extract_fields on it first")
            args = {"file": f}
        elif tool == "compare_documents":
            left, right = _file(step, "left", files), _file(step, "right", files)
            if left == right:
                raise PlanError("compare_documents needs two different files")
            if not {left, right} <= extracted:
                raise PlanError("compare_documents needs extract_fields on both files first")
            args = {"left": left, "right": right}
        elif tool == "check_requirements":
            reqs = step.get("requirements")
            if not isinstance(reqs, list) or not 1 <= len(reqs) <= MAX_REQUIREMENTS:
                raise PlanError(f"check_requirements needs 1 to {MAX_REQUIREMENTS} requirements")
            clean = []
            for r in reqs:
                text = r.get("text") if isinstance(r, dict) else r
                if not isinstance(text, str) or not 3 <= len(text.strip()) <= 500:
                    raise PlanError("each requirement needs a text of 3 to 500 characters")
                clean.append({"text": text.strip(), "critical": bool(isinstance(r, dict) and r.get("critical"))})
            args = {"requirements": clean}
            if request:
                args["requirements"], note = cover_requirements(clean, request)
                if note:
                    steps.append({"tool": tool, "args": args, "coverage_note": note})
                    continue
        else:  # search_document
            q = step.get("query")
            if not isinstance(q, str) or not q.strip():
                raise PlanError("search_document needs a query")
            args = {"query": q.strip()[:500]}
        steps.append({"tool": tool, "args": args})
    if not any(s["tool"] == REQUIRED_TOOL[workflow] for s in steps):
        raise PlanError(f"the {workflow} workflow needs a {REQUIRED_TOOL[workflow]} step")
    if workflow == "extract":
        # Checking the arithmetic is the point of an extraction: add calculate_totals where the model left it out.
        checked = {s["args"]["file"] for s in steps if s["tool"] == "calculate_totals"}
        for s in list(steps):
            if s["tool"] == "extract_fields" and s["args"]["file"] not in checked and len(steps) < MAX_PLAN_STEPS:
                steps.append({"tool": "calculate_totals", "args": {"file": s["args"]["file"]}, "added_by": "code"})
                checked.add(s["args"]["file"])
    return steps


def describe(steps: list[dict]) -> str:
    """Human-readable plan, shown in Manual mode."""
    out = []
    for i, s in enumerate(steps, 1):
        a = s["args"]
        if s["tool"] == "extract_fields":
            out.append(f"{i}. Extract the {a['kind'].replace('_', ' ')} fields from {a['file']}")
        elif s["tool"] == "calculate_totals":
            out.append(f"{i}. Check that the line items, tax and total of {a['file']} add up")
        elif s["tool"] == "compare_documents":
            out.append(f"{i}. Compare {a['left']} with {a['right']}, field by field")
        elif s["tool"] == "check_requirements":
            out.append(f"{i}. Check {len(a['requirements'])} requirement(s) against the documents")
        elif s["tool"] == "parse_document":
            out.append(f"{i}. Read {a['filename']}")
        else:
            out.append(f"{i}. Search the documents for: {a['query']}")
    return "\n".join(out)
