"""Regressions from the qwen2.5:1.5b smoke test (Dec 19): generic fixes, tested on dev documents and synthetic
ones, never on held-out cases.

- numerical extraction: amounts and line items a model misread are checked against the document's labelled
  text, so correct documents no longer produce false arithmetic findings (DOC_001)
- repetitive generation: its own error kind (not infrastructure), one corrective retry with a repetition
  penalty, then a deterministic fallback for documents with labelled text (DOC_016)
- incomplete requirement coverage: a plan that drops requested requirements is completed from the request,
  and requirement coverage is reported as its own metric (DOC_020)
"""
import json
import shutil
from types import SimpleNamespace

import litellm
import pytest

from agent import graph, llm, planning
from agent.llm import LLMError, classify_error, looks_repetitive
from common.config import get_settings
from evaluation import run_eval
from evaluation.scoring import score_case, summarize
from mcp_server import business, tools

DOCS = run_eval.DATASET / "dev" / "docs"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _upload(user: str, src: str) -> str:
    path = DOCS / src
    dest = get_settings().upload_dir / user / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    r = tools.parse_document({"user_id": user, "filename": path.name})
    assert r.ok, r.error
    return r.data["doc_id"]


def _model_says(monkeypatch, answer: dict):
    real = llm._fake
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps(answer) if p == "extract" else real(m, p))


def _extract(user, doc_id, kind="invoice"):
    r = tools.extract_fields({"user_id": user, "doc_id": doc_id, "kind": kind})
    assert r.ok, r.error
    return r.data


def _totals(user, doc_id):
    r = tools.calculate_totals({"user_id": user, "doc_id": doc_id})
    assert r.ok, r.error
    return r.data


# ---------------------------------------------------------------- numerical extraction (DOC_001)

MISREAD_INVOICE = {  # a dropped row, swapped digits in the VAT and an invented overall discount
    "invoice_number": "INV-7511", "supplier": "Red Sea Logistics", "currency": "EGP",
    "lines": [{"description": "Desk lamp LED", "quantity": 23, "unit_price": 623.58, "line_total": 14342.34},
              {"description": "Hand sanitizer 5L", "quantity": 12, "unit_price": 195.61, "line_total": 2347.32}],
    "subtotal": 19661.66, "discount": 500, "tax": 2572.63, "total": 22414.29,
}


def test_misread_amounts_are_corrected_from_the_document_so_no_false_arithmetic_errors(isolated_settings, monkeypatch):
    doc = _upload("u1", "S01/inv_01.pdf")
    _model_says(monkeypatch, MISREAD_INVOICE)
    out = _extract("u1", doc)
    f = out["fields"]
    assert len(f["lines"]) == 3 and f["lines"][2]["line_total"] == "2972.00"
    assert f["subtotal"] == "19661.66" and f["discount"] is None and f["total"] == "22414.29"
    assert f["tax"] == "2752.63"
    assert any("table row" in c for c in out["corrections"]) and any(c.startswith("tax") for c in out["corrections"])
    assert "discount" in out["invalid"]                       # 500 is printed nowhere: dropped, reported
    assert _totals("u1", doc)["findings"] == []               # the DOC_001 symptom


def test_without_grounding_the_same_answer_gives_the_false_findings(isolated_settings):
    """Shows the root cause: the arithmetic is right, the extracted inputs were wrong."""
    from common.schemas import InvoiceSchema

    doc = InvoiceSchema.model_validate(MISREAD_INVOICE)
    out = business.calculate_totals(doc, tools._rules(get_settings()))
    assert {f.field for f in out["findings"]} == {"subtotal", "total"}


def test_correct_extraction_is_left_untouched(isolated_settings):
    doc = _upload("u1", "S01/inv_01.pdf")
    out = _extract("u1", doc)                                  # fake model reads it correctly
    assert out["corrections"] == [] and out["valid"] and out["source"] == "model"


def test_an_amount_that_is_not_in_the_document_is_never_kept():
    from mcp_server.tools import _ground_in_text
    from common.schemas import InvoiceSchema

    doc = InvoiceSchema.model_validate({"tax": "99.99", "total": "123.45"})
    notes, dropped, details = _ground_in_text(doc, "INVOICE 1\nWe charge 123.45 for the work.")
    assert str(doc.total) == "123.45"                          # printed (without a label): kept
    assert doc.tax is None and dropped == ["tax"] and "does not appear" in details[0]


# ---------------------------------------------------------------- repetitive generation (DOC_016)

@pytest.fixture
def real_model(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "ollama/qwen2.5:1.5b")
    monkeypatch.setenv("LLM_API_BASE", "http://ollama.test:11434")
    monkeypatch.setattr(llm, "_sleep", lambda s: None)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _resp(text, finish="stop"):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish)],
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3), model="ollama/qwen2.5:1.5b")


OLLAMA_ABORT = "litellm.APIConnectionError: OllamaException - prediction aborted, token repeat limit reached"


def test_repetition_is_its_own_kind_not_an_outage():
    kind, retryable = classify_error(litellm.APIConnectionError(message=OLLAMA_ABORT, llm_provider="ollama", model="m"))
    assert kind == "repetition" and retryable
    assert not LLMError("repetition", "x").infra
    assert classify_error(litellm.APIConnectionError(message="Connection refused", llm_provider="ollama",
                                                     model="m"))[0] == "connection"
    assert looks_repetitive('{"lines": [' + '{"qty": 1}, ' * 60) and not looks_repetitive('{"total": 32880.75}')


def test_repetition_gets_one_retry_with_a_repetition_penalty(real_model, monkeypatch):
    calls = []
    def gen(**kw):
        calls.append(kw)
        if len(calls) == 1:
            raise litellm.APIConnectionError(message=OLLAMA_ABORT, llm_provider="ollama", model="m")
        return _resp('{"ok": true}')
    monkeypatch.setattr(litellm, "completion", gen)
    monkeypatch.setattr(llm, "wait_until_ready", lambda *a, **k: pytest.fail("a repetition is not an outage"))
    r = llm.complete([{"role": "user", "content": "x"}], "extract")
    assert r.attempts == 2 and "repeat_penalty" not in calls[0] and calls[1]["repeat_penalty"] == 1.3


def test_a_loop_that_hits_max_tokens_is_caught_and_a_second_loop_fails_as_repetition(real_model, monkeypatch):
    calls = []
    monkeypatch.setattr(litellm, "completion",
                        lambda **kw: calls.append(kw) or _resp('{"lines": [' + "1, " * 300, finish="length"))
    with pytest.raises(LLMError) as e:
        llm.complete([{"role": "user", "content": "x"}], "extract")
    assert e.value.kind == "repetition" and not e.value.infra and len(calls) == 2


def test_extraction_falls_back_to_the_labelled_text_when_the_model_loops(isolated_settings, monkeypatch):
    doc = _upload("u16", "S15/inv_15.xlsx")
    def loops(*a, **k):
        raise LLMError("repetition", "prediction aborted, token repeat limit reached", attempts=2)
    monkeypatch.setattr(llm, "complete", loops)
    out = _extract("u16", doc)
    f = out["fields"]
    assert out["source"] == "rules" and out["model_error"]["kind"] == "repetition"
    assert f["invoice_number"] == "INV-7172" and f["total"] == "32880.75" and len(f["lines"]) == 4
    assert f["lines"][3]["line_total"] == "-130.00" and f["discount"] is None
    assert any("could not produce an extraction (repetition)" in c for c in out["corrections"])
    assert _totals("u16", doc)["findings"] == []


def test_infrastructure_failures_are_not_hidden_by_the_fallback(isolated_settings, monkeypatch):
    doc = _upload("u16", "S15/inv_15.xlsx")
    def down(*a, **k):
        raise LLMError("connection", "Connection refused")
    monkeypatch.setattr(llm, "complete", down)
    r = tools.extract_fields({"user_id": "u16", "doc_id": doc, "kind": "invoice"})
    assert not r.ok and r.error.message.startswith("model call failed: connection")


def test_repetition_is_reported_as_a_model_error_not_an_infra_failure():
    case = {"case_id": "X", "scenario": "extraction", "tags": ["normal"], "expected_tool_calls": [],
            "expected_result": {"workflow": "extract", "extracted": {"total": 1}}, "expected_escalation": False}
    state = {"workflow": "extract", "status": "failed", "escalation": None, "docs": [], "extracted": {},
             "tool_calls": [{"tool": "extract_fields", "args": {}, "ok": False,
                             "error": {"code": "internal_error", "message": "model call failed: repetition (aborted)"}}]}
    row = score_case(case, state)
    assert row["outcome"] == "wrong_answer" and row["infra_error"] is None and row["model_error"]["kind"] == "repetition"
    s = summarize([{**row, "run": 1}])
    assert s["model_errors_by_kind"] == {"repetition": 1} and s["infra_failure_rate"] == 0.0


@pytest.mark.anyio
async def test_a_model_error_in_a_node_is_not_counted_as_infrastructure(monkeypatch):
    from mcp_server.server import mcp

    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)
    def loops(*a, **k):
        raise LLMError("repetition", "token repeat limit reached", purpose="classify")
    monkeypatch.setattr(llm, "complete", loops)
    state = await graph.run_task("u1", "What is the total?", [], autonomy_mode="agent")
    assert state["status"] == "failed" and state.get("infra_error") is None
    assert state["model_error"]["kind"] == "repetition"


# ---------------------------------------------------------------- requirement coverage (DOC_020)

REQUEST = ("Check these requirements against the contract: payment within 45 days of receipt; the supplier must "
           "insure the goods during transport; equipment has a 12 month warranty")


def test_a_plan_that_drops_requirements_is_completed_from_the_request():
    raw = [{"tool": "check_requirements", "requirements": [{"text": "Payment within 45 days of receipt", "critical": False}]}]
    (step,) = planning.validate_plan("verify", raw, ["contract.pdf"], request=REQUEST)
    texts = [r["text"] for r in step["args"]["requirements"]]
    assert texts == ["payment within 45 days of receipt", "the supplier must insure the goods during transport",
                     "equipment has a 12 month warranty"]
    assert [r["critical"] for r in step["args"]["requirements"]] == [False, True, False]
    assert "covered 1 of 3" in step["coverage_note"]


def test_merged_or_invented_requirements_are_replaced_by_the_listed_ones():
    merged = [{"text": REQUEST.split(": ", 1)[1], "critical": True}, {"text": "delivery within 3 days", "critical": False}]
    reqs, note = planning.cover_requirements(merged, REQUEST)
    assert len(reqs) == 3 and "dropped" in note


def test_complete_plans_and_requests_without_a_list_are_left_alone():
    full = planning.parse_requirements(REQUEST)
    assert planning.cover_requirements(full, REQUEST) == (full, None)
    one = [{"text": "late fees", "critical": False}]
    assert planning.cover_requirements(one, "Does the contract say anything about late fees?") == (one, None)


@pytest.mark.anyio
async def test_agent_checks_every_requested_requirement_even_when_the_plan_drops_two(isolated_settings, monkeypatch):
    from mcp_server.server import mcp

    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)
    _upload("u20", "S19/contract_19.pdf")
    real = llm._fake
    short = {"steps": [{"tool": "check_requirements",
                        "requirements": [{"text": "payment within 45 days of receipt", "critical": False}]}]}
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps(short) if p == "plan" else real(m, p))
    state = await graph.run_task("u20", REQUEST, ["contract_19.pdf"], autonomy_mode="agent")
    assert len(state["requirements"]) == 3 and "covered 1 of 3" in state["plan_error"]


def test_requirement_coverage_is_scored_separately_from_task_success():
    (case,) = run_eval.load_cases("dev", ["DOC_020"])
    state = {"workflow": "verify", "status": "answered", "escalation": None, "docs": [], "tool_calls": [],
             "requirements": [{"requirement": "payment within 45 days of receipt", "status": "unclear"}]}
    row = score_case(case, state)
    assert not row["task_success"] and row["requirement_coverage"] == pytest.approx(1 / 3, abs=1e-4)
    full = {**state, "requirements": [{"requirement": r["text"], "status": "satisfied"}
                                      for r in case["expected_result"]["requirements"]]}
    assert score_case(case, full)["requirement_coverage"] == 1.0
    assert summarize([{**row, "run": 1}])["requirement_coverage"] == pytest.approx(1 / 3, abs=1e-4)
