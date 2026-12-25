"""Routing check (RCA 0011): code corrects a workflow that the request and the documents contradict.

The two final-test failures were routed to "verify" although neither request lists a requirement. The held-out cases
are not used here: the tests repeat the same mistake on development cases.
"""
import asyncio
import json
import re

import pytest

from agent import llm, planning
from agent.verify import complete_unit
from evaluation import run_eval

CASES = [json.loads(x) for x in (run_eval.DATASET / "dev" / "cases.jsonl").read_text(encoding="utf-8").splitlines() if x]
HEAD = {"inv": "INVOICE INV-1", "po": "PURCHASE ORDER PO-1", "grn": "DELIVERY RECEIPT GRN-1", "contract": "SUPPLY AGREEMENT SA-1"}


@pytest.fixture(autouse=True)
def in_process_mcp(monkeypatch):
    from agent import graph
    from mcp_server.server import mcp

    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)


def run_eval_case(case, suffix=""):
    row, _ = asyncio.run(run_eval.run_case(case, run_eval.index_files(run_eval.DATASET / "dev" / "docs"), suffix))
    return row


def _docs(files):
    return [{"filename": f, "preview": HEAD.get(re.split(r"[_\d]", f)[0], "")} for f in files]


def _request(c):
    return c["conversation"][-1]["content"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["case_id"])
def test_a_correct_workflow_is_never_changed(case):
    want = case["expected_result"]["workflow"]
    assert planning.check_route(want, _request(case), _docs(case["state"]["documents"])) == (want, None)


@pytest.mark.parametrize("request_text, files, want", [
    ("Check this invoice against the order.", ["inv_1.pdf", "po_1.pdf"], "compare"),
    ("Verify the invoice against what was delivered.", ["inv_1.pdf", "grn_1.pdf"], "compare"),
    ("How many days do we have to pay under the agreement?", ["contract_1.pdf"], "qa"),
    ("By what date must the supplier deliver?", ["contract_1.pdf"], "qa"),
    # stays a requirement check
    ("Does the contract require insurance?", ["contract_1.pdf"], "verify"),
    ("Check whether the contract requires the supplier to insure the goods.", ["contract_1.pdf"], "verify"),
    ("Check the contract against our payment policy.", ["contract_1.pdf"], "verify"),
    ("Check these requirements against the invoice: it has a PO number; it has a tax line", ["inv_1.pdf", "po_1.pdf"], "verify"),
    ("Check that the invoice and the order both name a buyer.", ["inv_1.pdf", "po_1.pdf"], "verify"),
])
def test_verify_is_changed_only_when_request_and_documents_contradict_it(request_text, files, want):
    assert planning.check_route("verify", request_text, _docs(files))[0] == want


def test_manual_mode_uses_file_names_and_unknown_files_change_nothing():
    names = [{"filename": f, "preview": ""} for f in ("1_invoice_INV-2041.pdf", "2_purchase_order_PO-0815.pdf")]
    assert planning.check_route("verify", "Check the invoice against the order.", names)[0] == "compare"
    other = [{"filename": f, "preview": ""} for f in ("scan_a.pdf", "scan_b.pdf")]
    assert planning.check_route("verify", "Check one against the other.", other) == ("verify", None)


@pytest.mark.parametrize("scenario", ["invoice_comparison", "qa"])
def test_a_wrong_first_step_is_repaired_end_to_end(scenario, isolated_settings, monkeypatch):
    """The model sends every request to "verify"; the case must then end exactly as if it had been routed well."""
    cases = [c for c in CASES if c["scenario"] == scenario and ":" not in _request(c)
             and planning.check_route("verify", _request(c), _docs(c["state"]["documents"]))[0]
             == c["expected_result"]["workflow"]]
    assert len(cases) >= 3
    good = {r["case_id"]: r["task_success"] for r in (run_eval_case(c) for c in cases)}
    real = llm._fake
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps({"workflow": "verify", "confidence": 0.9})
                        if p == "classify" else real(m, p))
    bad = {r["case_id"]: r["task_success"] for r in (run_eval_case(c, "_misrouted") for c in cases)}
    assert bad == good and any(good.values())


# ---------------------------------------------------------------- the unit the model leaves out

PAY = "The buyer shall pay each invoice within 60 days of receipt. Delivery within 14 days of the order date."


@pytest.mark.parametrize("answer, question, text, want", [
    ("60", "Within how many days must invoices be paid under the contract?", PAY, "60 days"),
    ("60.", "How long does the buyer have to pay?", PAY, "60 days"),
    ("24", "How long is the warranty?", "All equipment carries a 24 month warranty.", "24 month"),
    ("60 days", "Within how many days must invoices be paid?", PAY, "60 days"),                 # already complete
    ("45", "Within how many days must invoices be paid?", PAY, "45"),                           # not in the text
    ("60", "How many boxes were ordered?", PAY, "60"),                                          # not about time
    ("30", "How long is the notice?", "Pay in 30 days. The term is 30 months.", "30"),          # two units printed
    ("60", "How many months is the warranty?", PAY, "60"),                                      # another unit asked
    ("60", "Within how many days must we pay?", "Total 160 days. Order 1,60 days.", "60"),      # part of a number
])
def test_the_unit_comes_from_the_cited_text_or_not_at_all(answer, question, text, want):
    assert complete_unit(answer, question, [text]) == want


def _new_wordings():
    path = run_eval.ROOT / "evaluation" / "examples" / "route_check_cases.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


@pytest.mark.parametrize("case_id, qwen_said", [("ROUTE_003", "45"), ("ROUTE_004", "21")])
def test_the_answers_qwen_gave_on_dec_25_now_pass(case_id, qwen_said, isolated_settings, monkeypatch):
    """Replays the model's real answers (a bare number, the right page) through the code."""
    case = next(c for c in _new_wordings() if c["case_id"] == case_id)
    real = llm._fake
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps({"answer": qwen_said, "citations": ["C1"], "confidence": 0.9})
                        if p == "answer" else real(m, p))
    assert run_eval_case(case)["task_success"]
