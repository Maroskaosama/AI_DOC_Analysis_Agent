"""RCA 0006: reproductions of the failure mechanisms behind the Llama 3.2 3B dev failures at 2c6bccd.

Each test reproduces, with the fake model and the dev documents, a mechanism that the results file
(results/dev_llama3.2-3b_2c6bccd_20261219_092547.json) points at. They assert the code's *current* behaviour,
so they are evidence, not fixes: no code, prompt, case, scorer or eval config changed (frozen until the Qwen run on
2c6bccd finishes). When a fix lands, the matching test fails on purpose: update it and docs/rca/0006 together.

A reproduced mechanism is not proof that it is what happened in the Llama run; the RCA says which ones are
confirmed by the results file and which stay hypotheses.
"""
import json
import shutil

import pytest

from agent import graph, llm, planning
from common.config import get_settings
from evaluation import run_eval
from mcp_server import tools
from mcp_server.retrieval import search

DOCS = run_eval.DATASET / "dev" / "docs"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def inprocess(monkeypatch):
    from mcp_server.server import mcp

    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)


def _upload(user: str, src: str) -> str:
    path = DOCS / src
    dest = get_settings().upload_dir / user / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    r = tools.parse_document({"user_id": user, "filename": path.name})
    assert r.ok, r.error
    return r.data["doc_id"]


def _override(monkeypatch, purpose: str, answer):
    real = llm._fake
    text = answer if isinstance(answer, str) else json.dumps(answer)
    monkeypatch.setattr(llm, "_fake", lambda m, p: text if p == purpose else real(m, p))


# ---------------------------------------------------------------- DOC_003/005/007/013: routed to qa

@pytest.mark.anyio
async def test_a_compare_request_with_low_classifier_confidence_is_corrected_on_an_invoice_and_po(
        isolated_settings, monkeypatch, inprocess):
    """Mechanism H-R2: below CLASSIFY_MIN_CONFIDENCE the agent falls back to qa. Since the routing check
    (RCA 0011) the uploaded invoice and order correct that fallback, so the comparison runs."""
    _upload("u3", "S03/inv_03.xlsx")
    _upload("u3", "S03/po_03.pdf")
    _override(monkeypatch, "classify", {"workflow": "compare", "confidence": graph.CLASSIFY_MIN_CONFIDENCE - 0.1})
    state = await graph.run_task("u3", "Do the quantities and prices on the invoice match the PO?",
                                 ["inv_03.xlsx", "po_03.pdf"], autonomy_mode="agent")
    assert state["workflow"] == "compare"
    assert "compare_documents" in [c["tool"] for c in state["tool_calls"]]
    assert any("workflow changed by code from qa to compare" in e for e in state["errors"])


# ---------------------------------------------------------------- DOC_012: calculate_totals left out

def test_plan_validation_adds_calculate_totals_to_extract_plans_but_not_to_compare_plans():
    files = ["inv_12.pdf", "po_12.docx"]
    raw = [{"tool": "extract_fields", "file": "inv_12.pdf", "kind": "invoice"},
           {"tool": "extract_fields", "file": "po_12.docx", "kind": "purchase_order"},
           {"tool": "compare_documents", "left": "inv_12.pdf", "right": "po_12.docx"}]
    compare = planning.validate_plan("compare", raw, files)
    assert "calculate_totals" not in [s["tool"] for s in compare]                    # accepted as is
    extract = planning.validate_plan("extract", raw[:1], files)
    assert [s["tool"] for s in extract] == ["extract_fields", "calculate_totals"]  # completed by code


@pytest.mark.anyio
async def test_doc_012_arithmetic_error_needs_calculate_totals(isolated_settings, monkeypatch, inprocess):
    """The template plan (with calculate_totals) finds arithmetic_error; the Llama plan's tool list does not."""
    _upload("u12", "S12/inv_12.pdf")
    _upload("u12", "S12/po_12.docx")
    files = ["inv_12.pdf", "po_12.docx"]
    request = "Compare the invoice with the purchase order."
    full = await graph.run_task("u12", request, files, autonomy_mode="agent")
    assert sorted(f["type"] for f in full["findings"]) == ["arithmetic_error", "total_mismatch"]

    monkeypatch.setattr(graph, "_GRAPH", None)
    llama_plan = {"steps": [{"tool": "extract_fields", "file": "inv_12.pdf", "kind": "invoice"},
                            {"tool": "extract_fields", "file": "po_12.docx", "kind": "purchase_order"},
                            {"tool": "compare_documents", "left": "inv_12.pdf", "right": "po_12.docx"}]}
    _override(monkeypatch, "plan", llama_plan)
    short = await graph.run_task("u12", request, files, autonomy_mode="agent")
    assert short["plan_source"] == "model"
    assert sorted(f["type"] for f in short["findings"]) == ["total_mismatch"]      # the DOC_012 result


# ---------------------------------------------------------------- DOC_017: invented currency kept

def test_doc_017_a_currency_printed_nowhere_is_left_out(isolated_settings, monkeypatch):
    doc = _upload("u17", "S16/inv_16.pdf")
    text = " ".join(c.text for c in search(get_settings().db_path, "u17", "invoice currency total", 10))
    assert "EGP" not in text and "currency" not in text.lower()
    real = llm._fake
    def with_currency(m, p):
        out = real(m, p)
        if p == "extract":
            d = json.loads(out)
            d["currency"] = "EGP"
            return json.dumps(d)
        return out
    monkeypatch.setattr(llm, "_fake", with_currency)
    r = tools.extract_fields({"user_id": "u17", "doc_id": doc, "kind": "invoice"})
    assert r.ok, r.error
    # Fixed after RCA 0007 (option A): currency is grounded like amounts, so the invented value is left out
    # and reported as missing, as the DOC_017 ground truth expects. Before the fix it was kept as "EGP".
    assert r.data["fields"]["currency"] is None
    assert "currency" in r.data["missing"] and r.data["valid"]
    assert any("currency: EGP does not appear" in c for c in r.data["corrections"])


# ---------------------------------------------------------------- DOC_040: answer dropped silently

@pytest.mark.anyio
async def test_doc_040_the_retrieved_chunk_holds_the_answer(isolated_settings):
    _upload("u40", "S30/contract_30.docx")
    hits = search(get_settings().db_path, "u40", "How long is the warranty on the equipment?", 5)
    assert hits and "24 month warranty" in hits[0].text and hits[0].page == 1


@pytest.mark.anyio
async def test_an_answer_without_a_usable_citation_becomes_not_found_with_no_error(
        isolated_settings, monkeypatch, inprocess):
    """Mechanism H-Q1: an answer whose citation matches no chunk (here an id from another prompt's format)
    is dropped by "no citation, no claim" and leaves no trace in the results row."""
    _upload("u40", "S30/contract_30.docx")
    _override(monkeypatch, "answer", {"answer": "24 months", "citations": ["E1"], "confidence": 0.9})
    state = await graph.run_task("u40", "How long is the warranty on the equipment?", ["contract_30.docx"],
                                 autonomy_mode="agent")
    assert state["status"] == "not_found" and state["answer"] is None
    assert state.get("errors", []) == []


# ---------------------------------------------------------------- DOC_023/037/038: satisfied -> unclear

@pytest.mark.parametrize("src,requirement,clause", [
    ("S22/contract_22.docx", "termination needs 90 days written notice", "terminate this agreement with 90 days written notice"),
    ("S31/contract_31.pdf", "the supplier must hold an ISO 9001 certificate", "must hold a valid ISO 9001 certificate"),
    ("S32/contract_32.pdf", "termination needs 60 days written notice", "terminate this agreement with 60 days written notice"),
])
def test_the_satisfying_clause_is_in_the_evidence_sent_to_the_model(isolated_settings, src, requirement, clause):
    """Retrieval is deterministic (BM25): the excerpt the model saw contained the clause, so the tool did not
    return 'no relevant text found'. The 'unclear' came from the check_requirement model call."""
    _upload("u", src)
    hits = search(get_settings().db_path, "u", requirement, 3)
    assert any(clause in h.text for h in hits)


def test_an_unparseable_requirement_answer_is_recorded_as_unclear(isolated_settings, monkeypatch):
    """Mechanism H-V2: invalid JSON from the model and a real 'unclear' look the same in the results row."""
    _upload("u23", "S22/contract_22.docx")
    _override(monkeypatch, "check_requirement", "The requirement is satisfied by clause 4.")
    r = tools.check_requirements({"user_id": "u23", "requirements": [
        {"text": "termination needs 90 days written notice", "critical": False}]})
    assert r.ok, r.error
    (res,) = r.data["results"]
    assert res["status"] == "unclear" and res["reason"] == "model answer was not valid"
