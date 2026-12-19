"""Thin LLM wrapper over LiteLLM so any provider can be swapped with LLM_MODEL
(e.g. "ollama/qwen2.5:3b", "ollama/llama3.2:3b" or "ollama/qwen2.5:1.5b" for quick local work,
served free by the ollama container).

Every call records model, tokens, latency, cost, attempts and truncation on an OTel span; this is the
raw data for the C2 model comparison (quality / latency / cost per task).

Local hardware guards: generation is capped (LLM_MAX_TOKENS), the context window is fixed
(LLM_NUM_CTX) and prompts are trimmed to fit it, transient failures are retried after a readiness
check, and every failure leaves as an LLMError with a kind, so callers can tell an infrastructure
failure from a wrong answer.
"""
from __future__ import annotations

import contextvars
import json
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass

from common.config import effective_prompt_version, get_settings
from common.telemetry import llm_calls, llm_cost, llm_errors, llm_latency, llm_tokens, mark_error, span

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

# Short structured answers need few tokens; everything else gets LLM_MAX_TOKENS.
_SHORT_PURPOSES = {"classify": 256, "rewrite_query": 256}
_CHARS_PER_TOKEN = 3.5      # conservative for English + numbers, so the estimate errs towards trimming
_CTX_MARGIN_TOKENS = 64     # chat template overhead
_sleep = time.sleep         # tests replace it
_REPETITION = re.compile(r"repeat(ition)? limit|token repeat|repetitive|repeated tokens", re.I)


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_s: float
    attempts: int = 1
    truncated: bool = False         # the model hit max_tokens (finish_reason == "length")
    prompt_trimmed: bool = False    # the prompt was shortened to fit LLM_NUM_CTX


class LLMError(RuntimeError):
    """A model call that failed after its retries. `kind` says whose fault it is:
    infrastructure (timeout, connection, server_error, rate_limit, model_missing) or the request itself
    (context_window, bad_request, auth, unknown) or the model's own output (repetition: generation stuck in a
    loop). Callers turn it into a failed task, never a crash."""

    INFRA_KINDS = frozenset({"timeout", "connection", "server_error", "rate_limit", "model_missing"})

    def __init__(self, kind: str, message: str, attempts: int = 1, purpose: str = ""):
        super().__init__(f"{kind}: {message}")
        self.kind, self.message, self.attempts, self.purpose = kind, message, attempts, purpose

    @property
    def infra(self) -> bool:
        return self.kind in self.INFRA_KINDS

    def as_dict(self) -> dict:
        return {"kind": self.kind, "message": self.message[:300], "attempts": self.attempts,
                "purpose": self.purpose, "infra": self.infra}


def classify_error(e: BaseException) -> tuple[str, bool]:
    """(kind, retryable) for a provider exception. Goes by class names in the MRO so it covers LiteLLM,
    OpenAI, httpx and builtin exceptions without importing them. Order matters: LiteLLM's Timeout is
    also an APIConnectionError, and ContextWindowExceededError is also a BadRequestError."""
    names = {c.__name__ for c in type(e).__mro__}
    if isinstance(e, LLMError):
        return e.kind, e.infra and e.kind != "model_missing"
    if _REPETITION.search(str(e)):
        # Ollama aborts a generation stuck in a loop ("prediction aborted, token repeat limit reached"); LiteLLM
        # may wrap it in any error class, so the message decides. A model behaviour, not a server outage.
        return "repetition", True
    if "ContextWindowExceededError" in names:
        return "context_window", False
    if names & {"Timeout", "APITimeoutError", "TimeoutError", "TimeoutException", "ReadTimeout", "ConnectTimeout"}:
        return "timeout", True
    if "NotFoundError" in names:
        return "model_missing", False     # e.g. "model 'qwen2.5:1.5b' not found, try pulling it first"
    if "RateLimitError" in names:
        return "rate_limit", True
    if names & {"ServiceUnavailableError", "InternalServerError", "BadGatewayError"}:
        return "server_error", True       # e.g. Ollama's "model runner has unexpectedly stopped"
    if names & {"APIConnectionError", "ConnectionError", "ConnectError", "RemoteProtocolError", "ReadError",
                "NetworkError", "ConnectionResetError", "BrokenPipeError"}:
        return "connection", True
    if names & {"AuthenticationError", "PermissionDeniedError"}:
        return "auth", False
    if "BadRequestError" in names:
        return "bad_request", False
    return "unknown", False


def max_tokens_for(purpose: str) -> int:
    cap = get_settings().llm_max_tokens
    return min(cap, _SHORT_PURPOSES.get(purpose, cap))


def estimate_tokens(text: str) -> int:
    return int(len(text) / _CHARS_PER_TOKEN) + 1


def fit_context(messages: list[dict], num_ctx: int, max_tokens: int) -> tuple[list[dict], bool]:
    """Keep the prompt inside the context window. Ollama silently drops the *start* of an oversized prompt
    (the system prompt and instructions go first), so we cut the middle of the longest message instead and
    say so in the text. Returns (messages, trimmed)."""
    budget = num_ctx - max_tokens - _CTX_MARGIN_TOKENS
    used = sum(estimate_tokens(m["content"]) for m in messages)
    if used <= budget or budget <= 0:
        return messages, False
    i = max(range(len(messages)), key=lambda k: len(messages[k]["content"]))
    text = messages[i]["content"]
    keep_chars = max(0, len(text) - int((used - budget) * _CHARS_PER_TOKEN) - 80)
    head, tail = text[: keep_chars * 2 // 3], text[len(text) - keep_chars // 3:] if keep_chars else ""
    out = [dict(m) for m in messages]
    out[i]["content"] = f"{head}\n[... {len(text) - keep_chars} characters left out to fit the context window ...]\n{tail}"
    return out, True


def _is_ollama(model: str) -> bool:
    return model.startswith(("ollama/", "ollama_chat/"))


def looks_repetitive(text: str, min_span: int = 200) -> bool:
    """True when the output ends in one short unit repeated over and over ("1, 1, 1, 1, ..."), the
    signature of a degenerate generation that ran until max_tokens."""
    tail = text[-600:]
    for n in range(1, 61):
        unit = tail[-n:]
        if not unit.strip():
            continue
        k = 1
        while (k + 1) * n <= len(tail) and tail[-(k + 1) * n:-k * n] == unit:
            k += 1
        if k >= 5 and k * n >= min_span:
            return True
    return False


def _litellm_call(messages: list[dict], max_tokens: int, json_mode: bool, timeout: float, penalize: bool = False):
    import litellm

    s = get_settings()
    kwargs: dict = {"max_tokens": max_tokens}
    if penalize:   # corrective retry after a repetition loop
        if _is_ollama(s.llm_model):
            kwargs["repeat_penalty"] = s.llm_retry_repeat_penalty
        else:
            kwargs["frequency_penalty"] = 0.5
    if s.llm_api_base:
        kwargs["api_base"] = s.llm_api_base
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if _is_ollama(s.llm_model):
        kwargs["num_ctx"] = s.llm_num_ctx     # Ollama option; otherwise the server default applies
    return litellm.completion(model=s.llm_model, messages=messages, temperature=s.llm_temperature,
                              timeout=timeout, num_retries=0, **kwargs)


def complete(messages: list[dict], purpose: str, json_mode: bool = False) -> LLMResult:
    """One model call. Transient failures (timeout, connection refused, 5xx) are retried LLM_MAX_RETRIES
    times; before retrying a connection or server error it waits for the server to be ready again.
    Raises LLMError (never a provider exception) when the call cannot be completed."""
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
            attempts, truncated, trimmed = 1, False, False
            if s.llm_model == "fake":
                text = _fake(messages, purpose)
                in_tok = sum(len(m["content"].split()) for m in messages)
                out_tok, cost, model = len(text.split()), 0.0, "fake"
            else:
                import litellm

                max_tokens = max_tokens_for(purpose)
                messages, trimmed = fit_context(messages, s.llm_num_ctx, max_tokens)
                sp.set_attribute("gen_ai.request.max_tokens", max_tokens)
                sp.set_attribute("llm.num_ctx", s.llm_num_ctx)
                sp.set_attribute("llm.prompt_trimmed", trimmed)
                resp, attempts = _call_with_retries(messages, purpose, max_tokens, json_mode, sp)
                choice = resp.choices[0]
                text = choice.message.content or ""
                truncated = getattr(choice, "finish_reason", None) == "length"
                in_tok, out_tok = resp.usage.prompt_tokens, resp.usage.completion_tokens
                model = resp.model or s.llm_model
                try:
                    cost = float(litellm.completion_cost(completion_response=resp))
                except Exception:
                    cost = 0.0  # unknown pricing (e.g. local model)
        except Exception as e:
            status = "error"
            mark_error(sp, getattr(e, "kind", None) or type(e).__name__)
            raise
        finally:
            elapsed = time.perf_counter() - start
            sp.set_attribute("llm.latency_ms", int(elapsed * 1000))
            llm_calls.add(1, {"model": s.llm_model, "purpose": purpose, "status": status})
            llm_latency.record(elapsed, {"model": s.llm_model, "purpose": purpose})
        latency = time.perf_counter() - start
        sp.set_attribute("gen_ai.response.model", model)
        sp.set_attribute("gen_ai.usage.input_tokens", in_tok)
        sp.set_attribute("gen_ai.usage.output_tokens", out_tok)
        sp.set_attribute("llm.cost_usd", cost)
        sp.set_attribute("llm.attempts", attempts)
        sp.set_attribute("llm.truncated", truncated)
        sp.set_attribute("prompt.version", effective_prompt_version())
        llm_tokens.add(in_tok, {"model": model, "direction": "input"})
        llm_tokens.add(out_tok, {"model": model, "direction": "output"})
        llm_cost.add(cost, {"model": model})
        return LLMResult(text, model, in_tok, out_tok, cost, latency, attempts, truncated, trimmed)


def _call_with_retries(messages: list[dict], purpose: str, max_tokens: int, json_mode: bool, sp):
    """Returns (response, attempts). A repetition loop (aborted by Ollama, or an answer that hit max_tokens
    while repeating itself) gets one corrective retry with a repetition penalty; after that it is an
    LLMError("repetition"), which is a model failure and is never counted as infrastructure."""
    s = get_settings()
    last_kind, penalize = "", False
    for attempt in range(1, s.llm_max_retries + 2):
        try:
            resp = _litellm_call(messages, max_tokens, json_mode, s.llm_timeout_s, penalize)
            choice = resp.choices[0]
            if getattr(choice, "finish_reason", None) == "length" and looks_repetitive(choice.message.content or ""):
                raise _Repetition("output hit max_tokens repeating itself")
            if attempt > 1:
                llm_errors.add(1, {"model": s.llm_model, "kind": last_kind, "recovered": True})
            return resp, attempt
        except Exception as e:  # provider exceptions never leave this function
            kind, retryable = classify_error(e)
            last_kind = kind
            sp.set_attribute("error.type", kind)
            msg = f"{type(e).__name__}: {e}"[:300]
            if kind == "repetition":
                retryable = retryable and not penalize   # one corrective retry, not a loop
            if not retryable or attempt > s.llm_max_retries:
                llm_errors.add(1, {"model": s.llm_model, "kind": kind, "recovered": False})
                raise LLMError(kind, msg, attempts=attempt, purpose=purpose) from e
            if kind == "repetition":
                penalize = True
                sp.set_attribute("llm.repeat_penalty_retry", True)
            elif kind in ("connection", "server_error"):
                ready = wait_until_ready(s.llm_recovery_wait_s)
                if not ready.ok:
                    llm_errors.add(1, {"model": s.llm_model, "kind": kind, "recovered": False})
                    raise LLMError(kind, f"{msg}; server not ready after {s.llm_recovery_wait_s:.0f}s: {ready.detail}",
                                   attempts=attempt, purpose=purpose) from e
            else:
                _sleep(s.llm_retry_backoff_s * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


class _Repetition(RuntimeError):
    """Raised internally for a degenerate answer; classify_error maps it to "repetition" by its message."""

    def __str__(self) -> str:
        return f"repetitive output: {self.args[0]} (repetition limit)"


# ---------------------------------------------------------------- readiness

@dataclass
class Readiness:
    ok: bool
    model: str
    detail: str
    kind: str = ""          # LLMError kind when not ok
    latency_s: float = 0.0


def _ollama_base() -> str:
    return (get_settings().llm_api_base or "http://localhost:11434").rstrip("/")


def _ollama_name(model: str) -> str:
    return model.split("/", 1)[1]


def check_ready(warm: bool = True) -> Readiness:
    """Is the configured model usable right now? For Ollama: the server answers and the model is pulled;
    with warm=True also one tiny generation, which loads the model into memory (a cold load on CPU takes
    tens of seconds, so it is better paid here than inside the first eval case)."""
    s = get_settings()
    start = time.perf_counter()
    model = s.llm_model
    if model == "fake":
        return Readiness(True, model, "fake model (offline, deterministic)")
    if _is_ollama(model):
        import httpx

        name = _ollama_name(model)
        try:
            r = httpx.get(f"{_ollama_base()}/api/tags", timeout=5.0)
            r.raise_for_status()
            have = {m.get("name", "") for m in r.json().get("models", [])}
        except Exception as e:
            kind, _ = classify_error(e)
            return Readiness(False, model, f"Ollama at {_ollama_base()} not reachable ({type(e).__name__}: {e})"[:300],
                             kind if kind != "unknown" else "connection", time.perf_counter() - start)
        if name not in have and f"{name}:latest" not in have:
            return Readiness(False, model, f"model {name} is not pulled in Ollama (run: ollama pull {name}); "
                                           f"available: {', '.join(sorted(have)) or 'none'}", "model_missing",
                             time.perf_counter() - start)
    if warm:
        try:
            _litellm_call([{"role": "user", "content": "Reply with OK."}], 4, False, max(s.llm_timeout_s, 120.0))
        except Exception as e:
            kind, _ = classify_error(e)
            return Readiness(False, model, f"test generation failed ({type(e).__name__}: {e})"[:300], kind,
                             time.perf_counter() - start)
    return Readiness(True, model, "ready" + (" (model loaded)" if warm else ""), "", time.perf_counter() - start)


def wait_until_ready(max_wait_s: float, interval_s: float = 5.0, warm: bool = False) -> Readiness:
    """Poll check_ready until the server is back or max_wait_s has passed (recovery after a crash or restart)."""
    deadline = time.monotonic() + max_wait_s
    while True:
        r = check_ready(warm=warm)
        if r.ok or r.kind == "model_missing" or time.monotonic() + interval_s > deadline:
            return r
        _sleep(interval_s)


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


def _fake_extract(prompt: str) -> dict:
    """Rule-based stand-in for extraction: reads 'Label: value' lines and table rows."""
    from document_processing.structured import rule_extract

    wanted = re.findall(r"^- (\w+):", prompt.split("DOCUMENT:")[0], re.M)
    doc = prompt.split("<<<", 1)[-1].split(">>>", 1)[0]
    return rule_extract(doc, wanted)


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
