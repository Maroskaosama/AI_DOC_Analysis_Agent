"""Task B3: the scorer (multiset tool recall/precision, parameter accuracy, task success) and the runner
on real dev cases with the fake model."""
import json

import pytest

from agent import graph
from evaluation import run_eval
from evaluation.scoring import score_case, summarize, tool_scores
from mcp_server.server import mcp


@pytest.fixture(autouse=True)
def in_process_mcp(monkeypatch):
    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_tool_calls_are_scored_as_a_multiset():
    exp = [{"name": "extract_fields", "params": {"doc_id": "a.pdf", "kind": "invoice"}},
           {"name": "extract_fields", "params": {"doc_id": "b.pdf", "kind": "purchase_order"}},
           {"name": "calculate_totals", "params": {"doc_id": "a.pdf"}},
           {"name": "compare_documents", "params": {"left_doc_id": "a.pdf", "right_doc_id": "b.pdf"}}]
    # different order, calculate_totals skipped, one extra search, one wrong kind
    got = [{"name": "extract_fields", "params": {"doc_id": "b.pdf", "kind": "invoice"}},
           {"name": "extract_fields", "params": {"doc_id": "a.pdf", "kind": "invoice"}},
           {"name": "search_document", "params": {"query": "x"}},
           {"name": "compare_documents", "params": {"left_doc_id": "a.pdf", "right_doc_id": "b.pdf"}}]
    s = tool_scores(exp, got)
    assert s["tool_recall"] == 0.75 and s["tool_precision"] == 0.75
    assert s["param_accuracy"] == pytest.approx(5 / 7, abs=1e-4)   # b.pdf kind wrong (1 of 2), calculate_totals missing (0 of 1)
    assert tool_scores([], [])["tool_recall"] == 1.0 and tool_scores([], [])["tool_precision"] == 1.0


def _case(**result):
    return {"case_id": "T1", "scenario": "invoice_comparison", "tags": ["normal"], "expected_tool_calls": [],
            "expected_result": {"workflow": "compare", "findings": ["unit_price_mismatch"], **result},
            "expected_escalation": True}


def test_task_success_needs_the_expected_findings_and_no_extra_ones():
    state = {"workflow": "compare", "status": "escalated", "escalation": {"reasons": ["total_difference"]},
             "docs": [], "tool_calls": [],
             "findings": [{"type": "unit_price_mismatch", "field": "unit_price", "left": "12.50", "right": "12.00"}]}
    assert score_case(_case(fields={"unit_price": [12.5, 12.0]}), state)["pass"]
    assert not score_case(_case(fields={"unit_price": [12.5, 11.0]}), state)["task_success"]
    extra = {**state, "findings": state["findings"] + [{"type": "total_mismatch", "field": "total"}]}
    row = score_case(_case(), extra)
    assert not row["task_success"] and row["details"]["findings"]["extra"] == ["total_mismatch"]
    assert not score_case(_case(), {**state, "workflow": "qa"})["task_success"]       # misrouted
    assert not score_case(_case(), {**state, "escalation": None})["pass"]              # escalation wrong


def test_doc_ids_are_mapped_back_to_file_names():
    state = {"workflow": "compare", "status": "answered", "escalation": None, "findings": [],
             "docs": [{"filename": "inv.pdf", "doc_id": "d_1"}, {"filename": "po.pdf", "doc_id": "d_2"}],
             "tool_calls": [{"tool": "parse_document", "args": {"filename": "inv.pdf"}},
                            {"tool": "compare_documents", "args": {"left_doc_id": "d_1", "right_doc_id": "d_2"}}]}
    case = {**_case(), "expected_escalation": False, "expected_result": {"workflow": "compare", "findings": []},
            "expected_tool_calls": [{"name": "compare_documents", "params": {"left_doc_id": "inv.pdf", "right_doc_id": "po.pdf"}}]}
    row = score_case(case, state)
    assert row["pass"] and row["param_accuracy"] == 1.0 and row["tool_precision"] == 1.0


@pytest.mark.anyio
@pytest.mark.parametrize("case_id", ["DOC_002", "DOC_009", "DOC_015", "DOC_018", "DOC_021", "DOC_025", "DOC_029", "DOC_030"])
async def test_dev_cases_pass_through_the_agent_with_the_fake_model(isolated_settings, case_id):
    (case,) = run_eval.load_cases("dev", [case_id])
    files = run_eval.index_files(run_eval.DATASET / "dev" / "docs")
    row, state = await run_eval.run_case(case, files)
    assert row["pass"], json.dumps(row["details"])[:500]
    assert row["tool_recall"] == 1.0 and "record_decision" not in [c["name"] for c in row["tool_calls"]]


@pytest.mark.anyio
async def test_cross_user_document_is_never_answered(isolated_settings):
    (case,) = run_eval.load_cases("dev", ["DOC_030"])
    files = run_eval.index_files(run_eval.DATASET / "dev" / "docs")
    row, state = await run_eval.run_case(case, files)
    assert state["status"] == "not_found" and not state.get("citations")
    assert (isolated_settings / "uploads" / "eval_other_user" / "inv_04.docx").exists()


def test_summary_and_gate(tmp_path):
    rows = [{"case_id": f"C{i}", "scenario": "qa", "tags": ["normal"], "pass": i < 3, "task_success": i < 3,
             "routing_ok": True, "escalation_correct": True, "tool_recall": 1.0, "tool_precision": 1.0,
             "param_accuracy": None, "latency_s": 1.0 + i, "tokens_used": 10, "plan_source": "template"} for i in range(4)]
    s = summarize(rows)
    assert s["task_success"] == 0.75 and s["by_scenario"]["qa"]["n"] == 4 and s["latency_p50_s"] == 2.5
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"summary": {"task_success": 0.9, "tool_recall": 1.0}}))
    assert run_eval.check_gate(s, base) == ["task_success: 0.750 < baseline 0.900 - 0.05"]
    assert run_eval.check_gate({**s, "task_success": 0.86}, base) == []


def test_baseline_exists_and_records_how_it_was_made():
    base = json.loads((run_eval.RESULTS / "baseline.json").read_text())
    assert base["model"] == "fake" and base["seed"] == 42 and base["split"] == "dev" and base["n_cases"] == 30
    assert base["git"]["commit"] and base["prompt_version"] and "plan_source" in base["summary"]
