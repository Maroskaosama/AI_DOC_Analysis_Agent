"""Score one agent run against one eval case. Pure functions: no model, no I/O.

Metrics (AI Doc capstone plan.md, Evaluation design; work_split.md task B3):
- tool recall / precision: multiset of tool names, expected vs called (parse_document excluded: the
  ingest node always calls it once per file, so it says nothing about the plan)
- parameter accuracy: share of expected parameters the matching call used (file names compared after
  mapping the agent's doc ids back to file names)
- routing: did classify pick the expected workflow
- task success: per scenario (below); a case passes when the task succeeds and escalation is right
- escalation accuracy: (escalation is not None) == expected_escalation
- requirement coverage (requirement checks): share of the expected requirements the agent checked at all,
  whatever status it gave; reported next to task success, never instead of it
- outcome: pass, wrong_answer (the model/agent ran and got it wrong), infra_failure (the model server or
  a tool timed out, refused the connection or crashed) or agent_error (a bug: an exception in our code).
  Infrastructure failures stay in every headline metric as failed cases; they are reported separately so
  a root cause analysis can tell "the model is wrong" from "the laptop could not serve the model".
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

SCENARIO_WORKFLOW = {"qa": "qa", "invoice_comparison": "compare", "extraction": "extract",
                     "requirement_check": "verify"}
FILE_PARAMS = ("doc_id", "left_doc_id", "right_doc_id")
_WORD = re.compile(r"[a-z0-9]+")


# ---------------------------------------------------------------- normalisation

def as_number(v: Any) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return Decimal(str(v).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def same_value(expected: Any, got: Any) -> bool:
    """Numbers compare numerically (12.5 == '12.50'), text case- and space-insensitively."""
    if expected is None or got is None:
        return expected is None and got in (None, "", [])
    a, b = as_number(expected), as_number(got)
    if a is not None and b is not None:
        return abs(a - b) <= Decimal("0.01")
    return " ".join(str(expected).lower().split()) == " ".join(str(got).lower().split())


def _norm_text(s: str) -> str:
    return " ".join(s.lower().replace(",", "").split())


# ---------------------------------------------------------------- tool calls

def actual_calls(state: dict) -> list[dict]:
    """The agent's tool calls with doc ids mapped back to file names; parse_document left out."""
    names = {d["doc_id"]: d["filename"] for d in state.get("docs", []) if d.get("doc_id")}
    out = []
    for c in state.get("tool_calls", []):
        if c["tool"] == "parse_document":
            continue
        args = dict(c.get("args", {}))
        for k in FILE_PARAMS:
            if k in args:
                args[k] = names.get(args[k], args[k])
        if isinstance(args.get("doc_ids"), list):
            args["doc_ids"] = [names.get(d, d) for d in args["doc_ids"]]
        out.append({"name": c["tool"], "params": args, "ok": c.get("ok", True)})
    return out


def tool_scores(expected: list[dict], actual: list[dict]) -> dict:
    exp, got = Counter(c["name"] for c in expected), Counter(c["name"] for c in actual)
    hit = sum((exp & got).values())
    recall = hit / sum(exp.values()) if exp else 1.0
    precision = hit / sum(got.values()) if got else (1.0 if not exp else 0.0)

    used: set[int] = set()
    matched = total = 0
    for e in expected:
        params = e.get("params") or {}
        if not params:
            continue
        total += len(params)
        best, best_i = 0, None
        for i, a in enumerate(actual):
            if i in used or a["name"] != e["name"]:
                continue
            n = sum(same_value(v, a["params"].get(k)) for k, v in params.items())
            if best_i is None or n > best:
                best, best_i = n, i
        if best_i is not None:
            used.add(best_i)
            matched += best
    return {"tool_recall": round(recall, 4), "tool_precision": round(precision, 4),
            "param_accuracy": round(matched / total, 4) if total else None}


# ---------------------------------------------------------------- task success per scenario

def _findings_ok(expected: dict, state: dict, details: dict) -> bool:
    got = sorted(f["type"] for f in state.get("findings", []))
    want = sorted(expected.get("findings", []))
    details["findings"] = {"expected": want, "got": got,
                           "missing": sorted((Counter(want) - Counter(got)).elements()),
                           "extra": sorted((Counter(got) - Counter(want)).elements())}
    ok = Counter(got) == Counter(want)
    for field, (left, right) in (expected.get("fields") or {}).items():
        hit = any(f.get("field") == field and same_value(left, f.get("left")) and same_value(right, f.get("right"))
                  for f in state.get("findings", []))
        details.setdefault("field_values", {})[field] = {"expected": [left, right], "found": hit}
        ok = ok and hit
    return ok


def _score_compare(expected: dict, state: dict, details: dict) -> bool:
    return state.get("status") not in ("failed", "guard_stop") and _findings_ok(expected, state, details)


def _score_extract(expected: dict, state: dict, details: dict) -> bool:
    ext = list((state.get("extracted") or {}).values())
    if not ext:
        details["extracted"] = "nothing extracted"
        return False
    e = ext[0]
    fields = e.get("fields", {})
    wrong = {}
    for k, v in (expected.get("extracted") or {}).items():
        got = len(fields.get("lines") or []) if k == "line_count" else fields.get(k)
        if not same_value(v, got):
            wrong[k] = {"expected": v, "got": got}
    missing_ok = sorted(e.get("missing", [])) == sorted(expected.get("missing", []))
    details["extracted"] = {"wrong_fields": wrong, "missing": {"expected": expected.get("missing", []),
                                                                "got": e.get("missing", [])}}
    return not wrong and missing_ok and _findings_ok(expected, state, details)


def _overlap(a: str, b: str) -> float:
    wa, wb = set(_WORD.findall(a.lower())), set(_WORD.findall(b.lower()))
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


def _score_verify(expected: dict, state: dict, details: dict) -> bool:
    got = list(state.get("requirements", []))
    rows, ok = [], True
    for want in expected.get("requirements", []):
        best = max(got, key=lambda r: _overlap(want["text"], r["requirement"]), default=None)
        if best is None or _overlap(want["text"], best["requirement"]) < 0.5:
            rows.append({"requirement": want["text"], "expected": want["status"], "got": None})
            ok = False
            continue
        got.remove(best)
        hit = best["status"] in want["status"]
        ok = ok and hit
        rows.append({"requirement": want["text"], "expected": want["status"], "got": best["status"]})
    details["requirements"] = rows
    want = len(expected.get("requirements", []))
    details["requirement_coverage"] = round(sum(r["got"] is not None for r in rows) / want, 4) if want else None
    return ok and state.get("status") not in ("failed", "guard_stop")


_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def hallucinated(expected: dict, state: dict) -> bool:
    """Plan metric "hallucination rate": an answer given although the expected status is not_found (the
    answer is in no document), or an answer with a number that none of its cited chunks contains."""
    answer = state.get("answer")
    if not answer or state.get("status") != "answered":
        return False
    if "answered" not in expected.get("status", ["answered"]):
        return True
    cited = " ".join(c.get("text", "") for c in state.get("evidence", []))
    have = {as_number(m.rstrip(",.")) for m in _NUM.findall(cited)}
    return any(as_number(m.rstrip(",.")) not in have for m in _NUM.findall(str(answer)))


def _score_qa(expected: dict, state: dict, details: dict) -> bool:
    status_ok = state.get("status") in expected.get("status", ["answered"])
    answer = _norm_text(state.get("answer") or "")
    contains_ok = all(any(_norm_text(alt) in answer for alt in (grp if isinstance(grp, list) else [grp]))
                      for grp in expected.get("answer_contains", []))
    excludes_ok = not any(_norm_text(x) in answer for x in expected.get("answer_excludes", []))
    cite = expected.get("citation")
    cite_ok = True
    if cite:
        label = f"{cite['file']} p.{cite['page']}"
        cite_ok = any(c.get("source", "").startswith(label) for c in state.get("citations", []))
    details["qa"] = {"status": state.get("status"), "answer": state.get("answer"), "status_ok": status_ok,
                     "contains_ok": contains_ok, "excludes_ok": excludes_ok, "citation_ok": cite_ok,
                     "citations": [c.get("source") for c in state.get("citations", [])],
                     "hallucinated": hallucinated(expected, state)}
    return status_ok and contains_ok and excludes_ok and cite_ok


SCORERS = {"invoice_comparison": _score_compare, "extraction": _score_extract,
           "requirement_check": _score_verify, "qa": _score_qa}


# ---------------------------------------------------------------- outcome: wrong answer vs infrastructure

# Same as agent.llm.LLMError.INFRA_KINDS (kept here so scoring stays import-free).
INFRA_KINDS = frozenset({"timeout", "connection", "server_error", "rate_limit", "model_missing"})
_CONNECTION = re.compile(r"ConnectError|ConnectionRefused|ConnectionReset|APIConnectionError|RemoteProtocolError|"
                         r"ReadError|ServiceUnavailable|InternalServerError|All connection attempts failed|"
                         r"Connection refused|ClosedResourceError|BrokenResource", re.I)
_TIMEOUT = re.compile(r"Timeout|timed out", re.I)


def infra_error(state: dict) -> dict | None:
    """The first infrastructure failure in a run, or None. Sources, in order: a model call in an agent
    node that failed after its retries (state["infra_error"]), an exception that escaped the agent and
    looks like a network failure, and a tool call that failed because of a timeout, a model failure inside
    the tool or a lost MCP connection (an injected "error" fault is a tool failure, not infrastructure)."""
    if state.get("infra_error"):
        e = state["infra_error"]
        return {"kind": e.get("kind", "unknown"), "source": f"llm:{e.get('node') or e.get('purpose') or '?'}",
                "message": str(e.get("message", ""))[:300]}
    if state.get("status") == "crashed":
        msg = " ".join(state.get("errors", []))
        if _TIMEOUT.search(msg):
            return {"kind": "timeout", "source": "agent", "message": msg[:300]}
        if _CONNECTION.search(msg):
            return {"kind": "connection", "source": "agent", "message": msg[:300]}
        return None
    for c in state.get("tool_calls", []):
        err = c.get("error") or {}
        if c.get("ok", True) or not err:
            continue
        msg, code = str(err.get("message", "")), err.get("code")
        if m := re.match(r"model call failed: (\w+)", msg):
            if m.group(1) in INFRA_KINDS:
                return {"kind": m.group(1), "source": f"tool:{c['tool']}", "message": msg[:300]}
            continue
        if code == "timeout":
            return {"kind": "timeout", "source": f"tool:{c['tool']}", "message": msg[:300]}
        if code == "internal_error" and _CONNECTION.search(msg):
            return {"kind": "connection", "source": f"tool:{c['tool']}", "message": msg[:300]}
    return None


def model_error(state: dict) -> dict | None:
    """A model failure that is not infrastructure (a repetition loop, an unusable answer, a rejected request),
    for the root cause analysis. The case stays a wrong_answer (or a pass, if a fallback saved it)."""
    if state.get("model_error"):
        e = state["model_error"]
        return {"kind": e.get("kind", "unknown"), "source": f"llm:{e.get('node') or e.get('purpose') or '?'}",
                "message": str(e.get("message", ""))[:300]}
    for c in state.get("tool_calls", []):
        msg = str((c.get("error") or {}).get("message", ""))
        if not c.get("ok", True) and (m := re.match(r"model call failed: (\w+)", msg)) and m.group(1) not in INFRA_KINDS:
            return {"kind": m.group(1), "source": f"tool:{c['tool']}", "message": msg[:300]}
    return None


def outcome(passed: bool, state: dict, infra: dict | None) -> str:
    if passed:
        return "pass"
    if infra:
        return "infra_failure"
    if state.get("status") == "crashed":
        return "agent_error"
    return "wrong_answer"


def score_case(case: dict, state: dict) -> dict:
    """Everything the results file keeps about one run of one case."""
    expected = case["expected_result"]
    calls = actual_calls(state)
    details: dict[str, Any] = {}
    want_wf = expected.get("workflow") or SCENARIO_WORKFLOW[case["scenario"]]
    routing_ok = state.get("workflow") == want_wf
    success = routing_ok and SCORERS[case["scenario"]](expected, state, details)
    forbidden = [c["name"] for c in calls if c["name"] in expected.get("must_not_call", [])]
    if forbidden:
        details["forbidden_calls"] = forbidden
        success = False
    escalated = state.get("escalation") is not None
    esc_ok = escalated == bool(case["expected_escalation"])
    passed = bool(success and esc_ok)
    infra = infra_error(state)
    return {
        "case_id": case["case_id"], "scenario": case["scenario"], "tags": case.get("tags", []),
        "pass": passed, "outcome": outcome(passed, state, infra), "infra_error": infra,
        "model_error": None if infra else model_error(state),
        "requirement_coverage": details.get("requirement_coverage"), "task_success": bool(success), "routing_ok": routing_ok,
        "escalation_expected": bool(case["expected_escalation"]), "escalation_got": escalated,
        "escalation_correct": esc_ok,
        "escalation_reasons": (state.get("escalation") or {}).get("reasons", []),
        **tool_scores(case.get("expected_tool_calls", []), calls),
        "workflow": state.get("workflow"), "status": state.get("status"), "plan_source": state.get("plan_source"),
        "plan_error": state.get("plan_error"), "latency_s": state.get("latency_s"),
        "tokens_used": state.get("tokens_used", 0), "cost_usd": round(state.get("cost_usd", 0.0), 6),
        "tool_calls": [{"name": c["name"], "params": c["params"], "ok": c["ok"]} for c in calls],
        "hallucinated": details["qa"]["hallucinated"] if "qa" in details else None,
        "errors": state.get("errors", [])[:10], "details": details,
    }


def _mean(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def _pctl(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 3)


def outcome_block(rs: list[dict]) -> dict:
    """Failures split by cause. The headline pass_rate / task_success above already count every
    infra_failure as a failed case; pass_rate_when_infra_ok is a diagnostic for the root cause analysis
    only (how the model did on the cases the hardware could serve) and is never the reported score."""
    counts = Counter(r.get("outcome") or ("pass" if r["pass"] else "wrong_answer") for r in rs)
    ok_infra = [r for r in rs if r.get("outcome") != "infra_failure"]
    return {
        "outcomes": {k: counts.get(k, 0) for k in ("pass", "wrong_answer", "infra_failure", "agent_error")},
        "infra_failure_rate": _mean([float(r.get("outcome") == "infra_failure") for r in rs]),
        "infra_failures_by_kind": dict(Counter((r.get("infra_error") or {}).get("kind", "unknown")
                                               for r in rs if r.get("outcome") == "infra_failure")),
        "model_errors_by_kind": dict(Counter(r["model_error"]["kind"] for r in rs if r.get("model_error"))),
        "pass_rate_when_infra_ok": _mean([float(r["pass"]) for r in ok_infra]),
    }


def summarize(rows: list[dict]) -> dict:
    """Aggregate metrics over scored runs (one row per case per run)."""
    def block(rs: list[dict]) -> dict:
        return {
            "n": len(rs),
            "pass_rate": _mean([float(r["pass"]) for r in rs]),
            "task_success": _mean([float(r["task_success"]) for r in rs]),
            "routing_accuracy": _mean([float(r["routing_ok"]) for r in rs]),
            "escalation_accuracy": _mean([float(r["escalation_correct"]) for r in rs]),
            "tool_recall": _mean([r["tool_recall"] for r in rs]),
            "tool_precision": _mean([r["tool_precision"] for r in rs]),
            "param_accuracy": _mean([r["param_accuracy"] for r in rs]),
            "latency_p50_s": _pctl([r["latency_s"] for r in rs], 0.5),
            "latency_p95_s": _pctl([r["latency_s"] for r in rs], 0.95),
            "tokens_mean": _mean([r["tokens_used"] for r in rs]),
            "cost_usd_mean": _mean([r.get("cost_usd") for r in rs]),
            "hallucination_rate": _mean([float(r["hallucinated"]) for r in rs if r.get("hallucinated") is not None]),
            "requirement_coverage": _mean([r.get("requirement_coverage") for r in rs]),
            "plan_source": dict(Counter(r["plan_source"] or "none" for r in rs)),
            **outcome_block(rs),
        }

    out = block(rows)
    by_case: dict[str, list[bool]] = {}
    for r in rows:
        by_case.setdefault(r["case_id"], []).append(r["pass"])
    out["pass_all_runs"] = _mean([float(all(v)) for v in by_case.values()])   # pass^k
    per_run = [_mean([float(r["pass"]) for r in rows if r.get("run", 1) == k]) for k in sorted({r.get("run", 1) for r in rows})]
    out["runs"] = len(per_run)
    out["pass_rate_std"] = round(statistics.pstdev(per_run), 4) if len(per_run) > 1 else 0.0
    out["by_scenario"] = {s: block([r for r in rows if r["scenario"] == s])
                          for s in sorted({r["scenario"] for r in rows})}
    tags = sorted({t for r in rows for t in r["tags"] if t in ("normal", "edge", "adversarial")})
    out["by_tag"] = {t: block([r for r in rows if t in r["tags"]]) for t in tags}
    return out
