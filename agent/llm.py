"""Thin LLM wrapper over LiteLLM so any provider can be swapped with LLM_MODEL
(e.g. "ollama/qwen2.5:3b" or "ollama/llama3.2:3b", served free by the
ollama container).

Every call records model, tokens, latency and cost on an OTel span; this is the
raw data for the C2 model comparison (quality / latency / cost per task).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

from common.config import get_settings
from common.telemetry import llm_cost, llm_tokens, span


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
    with span("llm.call", **{"gen_ai.request.model": s.llm_model, "llm.purpose": purpose}) as sp:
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
        latency = time.perf_counter() - start
        sp.set_attribute("gen_ai.response.model", model)
        sp.set_attribute("gen_ai.usage.input_tokens", in_tok)
        sp.set_attribute("gen_ai.usage.output_tokens", out_tok)
        sp.set_attribute("llm.cost_usd", cost)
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
    return "{}"
