"""Thin LLM wrapper over LiteLLM so any provider can be swapped with LLM_MODEL
(e.g. "ollama/qwen2.5:3b" or "ollama/llama3.2:3b", served free by the
ollama container).

Every call records model, tokens, latency and cost on an OTel span; this is the
raw data for the C2 model comparison (quality / latency / cost per task).
"""
from __future__ import annotations

import contextvars
import json
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass

from common.config import effective_prompt_version, get_settings
from common.telemetry import llm_calls, llm_cost, llm_latency, llm_tokens, mark_error, span

# Fault injection (traffic simulator, demos): extra seconds added to every model call. Set per task with
# slowdown() (the simulator), or for the whole app with {"llm": "slow:35"} in DATA_DIR/faults.json.
_delay_s: contextvars.ContextVar[float] = contextvars.ContextVar("llm_delay_s", default=0.0)


@contextmanager
def slowdown(seconds: float):
    token = _delay_s.set(seconds)
    try:
        yield
    finally:
        _delay_s.reset(token)


def _injected_delay() -> float:
    delay = _delay_s.get()
    path = get_settings().data_dir / "faults.json"
    if path.exists():
        try:
            fault = str(json.loads(path.read_text()).get("llm", ""))
            if fault.startswith("slow:"):
                delay = max(delay, float(fault.split(":", 1)[1]))
        except (ValueError, OSError, AttributeError):
            pass
    return delay


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_s: float


def complete(messages: list[dict], purpose: str, json_mode: bool = False) -> LLMResult:
    s = get_settings()
    start = time.perf_counter()
    with span("llm.call", **{"gen_ai.request.model": s.llm_model, "llm.purpose": purpose,
                             "gen_ai.operation.name": "chat"}) as sp:
        status = "ok"
        try:
            delay = _injected_delay()
            if delay > 0:
                sp.set_attribute("fault.llm_delay_s", delay)
                time.sleep(delay)
            if s.llm_model == "fake":
                text = _fake(messages, purpose)
                in_tok = sum(len(m["content"].split()) for m in messages)
                out_tok, cost, model = len(text.split()), 0.0, "fake"
            else:
                import litellm

                kwargs = {}
                if s.llm_api_base:
                    kwargs["api_base"] = s.llm_api_base
                if json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                resp = litellm.completion(
                    model=s.llm_model, messages=messages, temperature=s.llm_temperature, timeout=s.llm_timeout_s, **kwargs
                )
                text = resp.choices[0].message.content or ""
                in_tok, out_tok = resp.usage.prompt_tokens, resp.usage.completion_tokens
                model = resp.model or s.llm_model
                try:
                    cost = float(litellm.completion_cost(completion_response=resp))
                except Exception:
                    cost = 0.0  # unknown pricing (e.g. local model)
        except Exception as e:
            status = "error"
            mark_error(sp, f"{type(e).__name__}")
            raise
        finally:
            latency = time.perf_counter() - start
            sp.set_attribute("llm.latency_ms", int(latency * 1000))
            labels = {"model": s.llm_model, "purpose": purpose, "status": status}
            llm_calls.add(1, labels)
            llm_latency.record(latency, {"model": s.llm_model, "purpose": purpose})
        sp.set_attribute("gen_ai.response.model", model)
        sp.set_attribute("gen_ai.usage.input_tokens", in_tok)
        sp.set_attribute("gen_ai.usage.output_tokens", out_tok)
        sp.set_attribute("llm.cost_usd", cost)
        sp.set_attribute("prompt.version", effective_prompt_version())
        llm_tokens.add(in_tok, {"model": model, "direction": "input"})
        llm_tokens.add(out_tok, {"model": model, "direction": "output"})
        llm_cost.add(cost, {"model": model})
        return LLMResult(text, model, in_tok, out_tok, cost, latency)


def parse_json(text: str) -> dict:
    """Models sometimes wrap JSON in prose or code fences; pull out the first object."""
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise ValueError("no JSON object in model output")
    return json.loads(m.group(0))


def _fake(messages: list[dict], purpose: str) -> str:
    """Deterministic stand-in used by tests, CI and offline demos. Not a real model."""
    user = messages[-1]["content"]
    if purpose == "classify":
        low = user.split("REQUEST:")[-1].lower()
        wf = "compare" if "compare" in low or "match" in low else "extract" if "extract" in low else "verify" if "requirement" in low else "qa"
        return json.dumps({"workflow": wf, "reason": "keyword rule (fake model)"})
    if purpose == "rewrite_query":
        return json.dumps({"query": user.split("QUESTION:")[-1].strip()[:200]})
    if purpose == "answer":
        m = re.search(r"\[(C\d+)\]", user)
        if not m:
            return json.dumps({"answer": None, "citations": [], "confidence": 0.0})
        cid = m.group(1)
        snippet = user.split(f"[{cid}]", 1)[1].split("<<<", 1)[-1].split(">>>", 1)[0].strip()[:200]
        return json.dumps({"answer": snippet, "citations": [cid], "confidence": 0.6})
    if purpose == "extract":  # on a retry the last message is the error note; the document is earlier
        doc_msg = next((m["content"] for m in reversed(messages) if "DOCUMENT:" in m["content"]), user)
        return json.dumps(_fake_extract(doc_msg))
    if purpose == "check_requirement":
        return json.dumps(_fake_requirement(user))
    if purpose == "plan":
        return json.dumps({"steps": _fake_plan(user)})
    if purpose == "review":  # multi-agent Verifier: disputes nothing (the code checks already ran)
        return json.dumps({"disputed": [], "reason": "fake model: findings accepted"})
    if purpose == "supervise":  # multi-agent Supervisor: keeps the code's decision
        return json.dumps({"decision": "report", "reason": "fake model: no extra concern"})
    return "{}"


_LABELS = {
    "invoice_number": ("invoice number", "invoice no", "invoice #"),
    "po_number": ("po number", "po no", "po #", "purchase order number", "po reference"),
    "receipt_number": ("receipt number", "grn number", "delivery note number"),
    "supplier": ("supplier", "vendor", "seller"),
    "buyer": ("buyer", "customer", "bill to"),
    "currency": ("currency",),
    "invoice_date": ("invoice date",),
    "due_date": ("payment due date", "due date"),
    "order_date": ("order date",),
    "delivery_date": ("delivery date",),
    "received_date": ("received date", "date received"),
    "subtotal": ("subtotal", "sub total"),
    "discount": ("discount", "overall discount"),
    "tax": ("tax", "vat"),
    "total": ("total", "grand total", "total amount"),
}
_HEADINGS = {"invoice_number": "invoice", "po_number": "purchase order", "receipt_number": "delivery receipt"}
_ITEM = re.compile(
    r"item:\s*(?P<d>.+?)\s+qty\s+(?P<q>[\d.,]+)(?:\s+unit price\s+(?P<p>[\d.,]+))?(?:\s+\w{3})?(?:\s+line total\s+(?P<t>[\d.,]+))?",
    re.I,
)
_ROW_KEYS = {"description": ("description", "item"), "sku": ("sku", "code"), "quantity": ("qty", "quantity"),
             "unit_price": ("unit price", "price"), "line_total": ("line total", "amount", "total")}


def _fake_extract(prompt: str) -> dict:
    """Rule-based stand-in for extraction: reads 'Label: value' lines and table rows."""
    wanted = re.findall(r"^- (\w+):", prompt.split("DOCUMENT:")[0], re.M)
    doc = prompt.split("<<<", 1)[-1].split(">>>", 1)[0]
    out: dict = {}
    lines: list[dict] = []
    for raw in doc.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _ITEM.search(line):
            lines.append({"description": m["d"].strip(), "quantity": m["q"], "unit_price": m["p"], "line_total": m["t"]})
            continue
        if "|" in line:  # a table row from the parser: "Description: x | Qty: 10 | Unit price: 12.5"
            cells = dict(_split_label(c) for c in line.split("|") if ":" in c)
            row = {k: next((cells[a] for a in aliases if a in cells), None) for k, aliases in _ROW_KEYS.items()}
            if row["description"] and row["quantity"]:
                lines.append(row)
            continue
        low = line.lower()
        for field, heading in _HEADINGS.items():
            if low.startswith(heading + " ") and ":" not in line and field not in out:
                out[field] = line[len(heading):].strip()
        if ":" in line:
            label, value = _split_label(line)
            for field, aliases in _LABELS.items():
                if label in aliases and field not in out:
                    out[field] = value
                    if field == "total" and (cur := re.search(r"\b([A-Z]{3})\b", value)):
                        out.setdefault("currency", cur.group(1))
    out["lines"] = lines
    return {k: out.get(k) for k in wanted} if wanted else out


def _split_label(text: str) -> tuple[str, str]:
    label, _, value = text.partition(":")
    return label.strip().lower(), value.strip()


def _fake_requirement(prompt: str) -> dict:
    """Satisfied when an excerpt contains most of the requirement's content words, else unclear."""
    req = prompt.split("REQUIREMENT:", 1)[-1].split("\n", 1)[0]
    words = {w for w in re.findall(r"[a-z0-9]+", req.lower()) if len(w) > 3}
    best, best_id = 0.0, None
    for eid, text in re.findall(r"\[(E\d+)\][^\n]*\n<<<\n(.*?)\n>>>", prompt, re.S):
        found = set(re.findall(r"[a-z0-9]+", text.lower()))
        score = len(words & found) / len(words) if words else 0.0
        if score > best:
            best, best_id = score, eid
    if best >= 0.6:
        return {"status": "satisfied", "evidence": [best_id], "reason": "excerpt contains the requirement terms", "confidence": 0.8}
    return {"status": "unclear", "evidence": [], "reason": "no excerpt clearly addresses it", "confidence": 0.3}


def _fake_plan(prompt: str) -> list[dict]:
    """Reads the plan prompt back (workflow, files with their first lines, request) and returns the
    template plan, which is what a well-behaved model would write."""
    from agent.planning import template_plan

    wf = re.search(r'for a "(\w+)" task', prompt)
    files = prompt.split("FILES", 1)[-1].split("REQUEST:", 1)[0]
    docs = [{"filename": m.group(1).strip(), "preview": m.group(2)}
            for m in re.finditer(r"^- (.+?) \| (.*)$", files, re.M)]
    request = prompt.split("REQUEST:", 1)[-1].split("\n\nRules:", 1)[0].strip()
    return template_plan(wf.group(1) if wf else "qa", request, docs)
