"""Local-model hardening: bounded LLM calls, graceful failures, readiness, per-case checkpoints, resume,
and infrastructure failures reported apart from wrong answers (but still counted in the score)."""
import json
from types import SimpleNamespace

import litellm
import pytest

from agent import graph, llm
from agent.llm import LLMError, classify_error, fit_context
from evaluation import run_eval
from evaluation.scoring import infra_error, score_case, summarize


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def real_model(monkeypatch):
    """Settings for a (mocked) Ollama model; no network is touched."""
    monkeypatch.setenv("LLM_MODEL", "ollama/qwen2.5:1.5b")
    monkeypatch.setenv("LLM_API_BASE", "http://ollama.test:11434")
    monkeypatch.setenv("LLM_MAX_RETRIES", "2")
    monkeypatch.setattr(llm, "_sleep", lambda s: None)
    from common.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _resp(text='{"ok": true}', finish="stop"):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish)],
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3), model="ollama/qwen2.5:1.5b")


def _conn_error():
    return litellm.APIConnectionError(message="Connection refused", llm_provider="ollama", model="qwen2.5:1.5b")


# ---------------------------------------------------------------- error classification

def test_provider_errors_are_classified_by_cause():
    assert classify_error(litellm.Timeout(message="t", model="m", llm_provider="ollama")) == ("timeout", True)
    assert classify_error(_conn_error()) == ("connection", True)
    assert classify_error(litellm.InternalServerError(message="model runner has unexpectedly stopped",
                                                      llm_provider="ollama", model="m")) == ("server_error", True)
    assert classify_error(litellm.ContextWindowExceededError(message="too long", model="m",
                                                             llm_provider="ollama")) == ("context_window", False)
    assert classify_error(litellm.NotFoundError(message="not found", model="m", llm_provider="ollama")) == ("model_missing", False)
    assert classify_error(ConnectionRefusedError()) == ("connection", True)
    assert classify_error(ValueError("x")) == ("unknown", False)


# ---------------------------------------------------------------- bounded calls

def test_max_tokens_and_context_window_are_sent_to_ollama(real_model, monkeypatch):
    seen = {}
    monkeypatch.setenv("LLM_MAX_TOKENS", "300")
    monkeypatch.setenv("LLM_NUM_CTX", "4096")
    from common.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(litellm, "completion", lambda **kw: seen.update(kw) or _resp(finish="length"))
    r = llm.complete([{"role": "user", "content": "hi"}], "extract", json_mode=True)
    assert seen["max_tokens"] == 300 and seen["num_ctx"] == 4096 and seen["num_retries"] == 0
    assert seen["api_base"] == "http://ollama.test:11434"
    assert r.truncated and r.attempts == 1
    llm.complete([{"role": "user", "content": "hi"}], "classify")
    assert seen["max_tokens"] == 256        # short structured answers get a smaller cap


def test_oversized_prompt_is_trimmed_in_the_middle_not_at_the_start():
    system = {"role": "system", "content": "SYSTEM RULES"}
    user = {"role": "user", "content": "INSTRUCTIONS " + "x" * 20_000 + " FINAL RULES"}
    out, trimmed = fit_context([system, user], num_ctx=2048, max_tokens=512)
    assert trimmed and out[0] == system
    text = out[1]["content"]
    assert text.startswith("INSTRUCTIONS") and text.endswith("FINAL RULES") and "left out to fit" in text
    assert sum(llm.estimate_tokens(m["content"]) for m in out) <= 2048 - 512
    same, trimmed = fit_context([system], 2048, 512)
    assert not trimmed and same == [system]


# ---------------------------------------------------------------- retries and recovery

def test_connection_error_waits_for_the_server_then_retries(real_model, monkeypatch):
    calls, waits = [], []
    def flaky(**kw):
        calls.append(1)
        if len(calls) == 1:
            raise _conn_error()
        return _resp()
    monkeypatch.setattr(litellm, "completion", flaky)
    monkeypatch.setattr(llm, "wait_until_ready", lambda s, **k: waits.append(s) or llm.Readiness(True, "m", "ready"))
    r = llm.complete([{"role": "user", "content": "q"}], "plan")
    assert r.attempts == 2 and len(waits) == 1


def test_failure_after_retries_is_an_llm_error_not_a_provider_exception(real_model, monkeypatch):
    calls = []
    def timeout(**kw):
        calls.append(1)
        raise litellm.Timeout(message="read timed out", model="m", llm_provider="ollama")
    monkeypatch.setattr(litellm, "completion", timeout)
    with pytest.raises(LLMError) as e:
        llm.complete([{"role": "user", "content": "q"}], "answer")
    assert e.value.kind == "timeout" and e.value.infra and e.value.attempts == 3 and len(calls) == 3


def test_server_that_does_not_recover_stops_retrying(real_model, monkeypatch):
    calls = []
    monkeypatch.setattr(litellm, "completion", lambda **kw: calls.append(1) or (_ for _ in ()).throw(_conn_error()))
    monkeypatch.setattr(llm, "wait_until_ready", lambda s, **k: llm.Readiness(False, "m", "down", "connection"))
    with pytest.raises(LLMError, match="server not ready"):
        llm.complete([{"role": "user", "content": "q"}], "answer")
    assert len(calls) == 1


def test_bad_requests_are_not_retried(real_model, monkeypatch):
    calls = []
    def bad(**kw):
        calls.append(1)
        raise litellm.BadRequestError(message="bad", model="m", llm_provider="ollama")
    monkeypatch.setattr(litellm, "completion", bad)
    with pytest.raises(LLMError) as e:
        llm.complete([{"role": "user", "content": "q"}], "answer")
    assert e.value.kind == "bad_request" and not e.value.infra and len(calls) == 1


# ---------------------------------------------------------------- readiness

def test_readiness_reports_server_down_missing_model_and_ready(real_model, monkeypatch):
    import httpx

    def down(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "get", down)
    r = llm.check_ready()
    assert not r.ok and r.kind == "connection" and "not reachable" in r.detail

    tags = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"models": [{"name": "qwen2.5:3b"}]})
    monkeypatch.setattr(httpx, "get", lambda *a, **k: tags)
    r = llm.check_ready()
    assert not r.ok and r.kind == "model_missing" and "ollama pull qwen2.5:1.5b" in r.detail

    tags = SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"models": [{"name": "qwen2.5:1.5b"}]})
    monkeypatch.setattr(httpx, "get", lambda *a, **k: tags)
    monkeypatch.setattr(litellm, "completion", lambda **kw: _resp("OK"))
    assert llm.check_ready(warm=True).ok


def test_wait_until_ready_polls_until_the_server_is_back(real_model, monkeypatch):
    states = iter([llm.Readiness(False, "m", "down", "connection")] * 2 + [llm.Readiness(True, "m", "ready")])
    monkeypatch.setattr(llm, "check_ready", lambda warm=False: next(states))
    assert llm.wait_until_ready(60, interval_s=1).ok


def test_fake_model_is_always_ready():
    assert llm.check_ready().ok


# ---------------------------------------------------------------- graceful handling in the agent and tools

@pytest.mark.anyio
async def test_model_failure_fails_the_task_gracefully_and_is_marked_infra(monkeypatch):
    from mcp_server.server import mcp

    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)
    def down(*a, **k):
        raise LLMError("connection", "APIConnectionError: Connection refused", attempts=2, purpose="classify")
    monkeypatch.setattr(llm, "complete", down)
    state = await graph.run_task("u1", "What is the total?", [], autonomy_mode="agent")
    assert state["status"] == "failed" and state["infra_error"]["kind"] == "connection"
    assert any("model call failed in classify" in e for e in state["errors"])
    case = {"case_id": "Q1", "scenario": "qa", "tags": ["normal"], "expected_tool_calls": [],
            "expected_result": {"workflow": "qa", "status": ["answered"]}, "expected_escalation": False}
    row = score_case(case, state)
    assert not row["pass"] and row["outcome"] == "infra_failure" and row["infra_error"]["kind"] == "connection"


def test_model_failure_inside_a_tool_is_not_retried_again_by_the_client(monkeypatch):
    from mcp_server import tools

    def down(*a, **k):
        raise LLMError("server_error", "InternalServerError: runner stopped")
    monkeypatch.setattr(llm, "complete", down)
    with pytest.raises(tools.ToolFailure) as e:
        tools._llm([{"role": "user", "content": "x"}], "extract")
    assert e.value.error.message.startswith("model call failed: server_error") and not e.value.error.retryable


# ---------------------------------------------------------------- outcome classification and summary

def _state(**kw):
    return {"workflow": "qa", "status": "failed", "escalation": None, "docs": [], "tool_calls": [], **kw}


def test_infra_failures_are_told_apart_from_tool_faults_and_bugs():
    tool = lambda code, msg: {"tool": "extract_fields", "args": {}, "ok": False, "error": {"code": code, "message": msg}}  # noqa: E731
    assert infra_error(_state(tool_calls=[tool("timeout", "no answer in 120s")]))["kind"] == "timeout"
    assert infra_error(_state(tool_calls=[tool("internal_error", "model call failed: connection (refused)")]))["kind"] == "connection"
    assert infra_error(_state(tool_calls=[tool("internal_error", "httpx.ConnectError: All connection attempts failed")]))["kind"] == "connection"
    assert infra_error(_state(tool_calls=[tool("internal_error", "injected fault")])) is None          # a tool failure
    assert infra_error(_state(tool_calls=[tool("internal_error", "model call failed: bad_request (x)")])) is None
    assert infra_error(_state(status="crashed", errors=["APIConnectionError: Connection refused"]))["kind"] == "connection"
    assert infra_error(_state(status="crashed", errors=["KeyError: 'doc_id'"])) is None


def _row(i, outcome):
    kind = {"kind": "connection", "source": "llm:classify", "message": ""} if outcome == "infra_failure" else None
    return {"case_id": f"C{i}", "scenario": "qa", "tags": ["normal"], "pass": outcome == "pass", "outcome": outcome,
            "infra_error": kind, "task_success": outcome == "pass", "routing_ok": True, "escalation_correct": True,
            "tool_recall": 1.0, "tool_precision": 1.0, "param_accuracy": None, "latency_s": 1.0, "tokens_used": 0,
            "cost_usd": 0.0, "hallucinated": None, "plan_source": "template", "run": 1}


def test_infra_failures_stay_in_the_headline_score():
    rows = [_row(i, "pass") for i in range(7)] + [_row(i, "wrong_answer") for i in range(7, 27)] + \
           [_row(i, "infra_failure") for i in range(27, 40)]
    s = summarize(rows)
    assert s["pass_rate"] == 0.175 and s["task_success"] == 0.175          # 7/40: crashed cases are not dropped
    assert s["outcomes"] == {"pass": 7, "wrong_answer": 20, "infra_failure": 13, "agent_error": 0}
    assert s["infra_failure_rate"] == 0.325 and s["infra_failures_by_kind"] == {"connection": 13}
    assert s["pass_rate_when_infra_ok"] == pytest.approx(7 / 27, abs=1e-4)  # diagnostic only
    assert s["by_scenario"]["qa"]["outcomes"]["infra_failure"] == 13
    line = run_eval.outcome_line(s)
    assert "pass 7/40 (17.5%)" in line and "the score stays 17.5%" in line


# ---------------------------------------------------------------- checkpoint and resume

@pytest.fixture
def runner_env(monkeypatch, tmp_path):
    """run_eval.configure writes os.environ and module globals; record them so they are restored."""
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("PROMPT_VERSION", raising=False)
    monkeypatch.delenv("LLM_API_BASE", raising=False)
    monkeypatch.setattr(graph, "_MCP_SERVER", None)
    monkeypatch.setattr(graph, "_GRAPH", None)
    return tmp_path / "results"


CASES = "DOC_002,DOC_009,DOC_015"


def _argv(out, *extra):
    return ["--split", "dev", "--model", "fake", "--cases", CASES, "--out", str(out), "--quiet", "--run-id", "t1", *extra]


def test_interrupted_run_resumes_without_rerunning_finished_cases(runner_env, monkeypatch, capsys):
    out = runner_env
    real = run_eval.run_case
    seen = []

    async def dies_on_second(case, files, suffix=""):
        seen.append(case["case_id"])
        if len(seen) == 2:
            raise KeyboardInterrupt
        return await real(case, files, suffix)
    monkeypatch.setattr(run_eval, "run_case", dies_on_second)
    assert run_eval.main(_argv(out)) == run_eval.EXIT_INTERRUPTED
    ckpt = run_eval.checkpoint_path(out, "t1")
    header, lines = run_eval.read_checkpoint(ckpt)
    assert header["case_ids"] == CASES.split(",") and [ln["case_id"] for ln in lines] == ["DOC_002"]

    # a fresh start with the same run id is refused, and so is a resume with another model
    with pytest.raises(SystemExit, match="--resume t1"):
        run_eval.main(_argv(out))
    with pytest.raises(SystemExit, match="config changed"):
        run_eval.main(["--resume", "t1", "--out", str(out), "--model", "ollama/qwen2.5:1.5b", "--no-preflight"])

    seen.clear()
    monkeypatch.setattr(run_eval, "run_case", lambda c, f, s="": (seen.append(c["case_id"]), real(c, f, s))[1])
    assert run_eval.main(["--resume", "t1", "--out", str(out), "--quiet"]) == 0
    assert seen == ["DOC_009", "DOC_015"]                   # DOC_002 was not run again
    result = json.loads((out / "t1.json").read_text())
    assert [r["case_id"] for r in result["cases"]] == CASES.split(",")
    assert result["cases"][0] == lines[0]["row"] and result["sessions"] == 2
    assert result["summary"]["outcomes"]["pass"] == 3 and not ckpt.exists()


def test_half_written_last_line_is_ignored(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text(json.dumps({"type": "header", "case_ids": []}) + "\n" +
                 json.dumps({"type": "case", "case_id": "A", "run": 1, "row": {}}) + "\n" + '{"type": "case", "ca')
    header, lines = run_eval.read_checkpoint(p)
    assert [ln["case_id"] for ln in lines] == ["A"]


def _infra_row(case):
    row = _row(0, "infra_failure")
    return {**row, "case_id": case["case_id"], "scenario": case["scenario"], "status": "failed", "workflow": "qa",
            "escalation_got": False, "escalation_expected": False}


def test_run_stops_resumably_after_repeated_infra_failures(runner_env, monkeypatch):
    out = runner_env

    async def infra(case, files, suffix=""):
        return _infra_row(case), {}
    monkeypatch.setattr(run_eval, "run_case", infra)
    monkeypatch.setattr(run_eval, "_ready", lambda wait, warm: llm.Readiness(True, "fake", "ready"))
    assert run_eval.main(_argv(out, "--max-infra-streak", "2")) == run_eval.EXIT_STOPPED
    _, lines = run_eval.read_checkpoint(run_eval.checkpoint_path(out, "t1"))
    assert len(lines) == 2 and not (out / "t1.json").exists()


def test_run_stops_when_the_server_does_not_recover(runner_env, monkeypatch):
    out = runner_env

    async def infra(case, files, suffix=""):
        return _infra_row(case), {}
    monkeypatch.setattr(run_eval, "run_case", infra)
    ready = iter([llm.Readiness(True, "fake", "ready"), llm.Readiness(False, "fake", "refused", "connection")])
    monkeypatch.setattr(run_eval, "_ready", lambda wait, warm: next(ready))
    assert run_eval.main(_argv(out)) == run_eval.EXIT_STOPPED
    _, lines = run_eval.read_checkpoint(run_eval.checkpoint_path(out, "t1"))
    assert len(lines) == 1


def test_preflight_failure_runs_no_case(runner_env, monkeypatch):
    out = runner_env
    ran = []
    monkeypatch.setattr(run_eval, "run_case", lambda *a, **k: ran.append(1))
    monkeypatch.setattr(run_eval, "_ready", lambda wait, warm: llm.Readiness(False, "m", "model not pulled", "model_missing"))
    assert run_eval.main(_argv(out)) == run_eval.EXIT_NOT_READY
    assert not ran and not run_eval.checkpoint_path(out, "t1").exists()   # so the same command can simply run again


def test_check_only_reports_readiness(runner_env, capsys):
    assert run_eval.main(["--check", "--model", "fake"]) == 0
    assert "READY" in capsys.readouterr().out
