import json

import pytest

from agent import graph
from mcp_server.server import mcp
from tests.conftest import make_invoice_pdf


@pytest.fixture(autouse=True)
def in_process_mcp(monkeypatch):
    # Real MCP protocol, but the server runs in-process instead of over HTTP.
    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)


@pytest.mark.anyio
async def test_qa_answers_with_citation(isolated_settings):
    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    st = await graph.run_task("u1", "What is the payment due date?", ["inv.pdf"])
    assert st["workflow"] == "qa"
    assert st["status"] == "answered"
    assert st["citations"] and st["citations"][0]["source"].startswith("inv.pdf p.")
    assert [c["tool"] for c in st["tool_calls"]] == ["parse_document", "search_document"]


@pytest.mark.anyio
async def test_not_found_instead_of_guessing(isolated_settings):
    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    st = await graph.run_task("u1", "zzqx unicorn?", ["inv.pdf"])
    assert st["status"] == "not_found" and st["answer"] is None


@pytest.mark.anyio
async def test_broken_tool_retries_then_fails_gracefully(isolated_settings):
    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    (isolated_settings / "faults.json").write_text(json.dumps({"search_document": "error"}))
    st = await graph.run_task("u1", "What is the payment due date?", ["inv.pdf"])
    search = [c for c in st["tool_calls"] if c["tool"] == "search_document"][0]
    assert search["attempts"] == 3  # 1 try + 2 retries
    assert st["status"] == "failed" and st["answer"] is None


@pytest.mark.anyio
async def test_other_workflows_not_yet_supported(isolated_settings):
    st = await graph.run_task("u1", "Compare the invoice with the purchase order", [])
    assert st["status"] == "unsupported"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_unreadable_upload_stops_before_search(isolated_settings):
    p = isolated_settings / "uploads" / "u1" / "bad.pdf"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"%PDF-1.7 broken")
    st = await graph.run_task("u1", "What is the total?", ["bad.pdf"])
    assert st["status"] == "failed"
    assert [c["tool"] for c in st["tool_calls"]] == ["parse_document"]


@pytest.mark.anyio
async def test_echoed_placeholder_answer_is_dropped(isolated_settings, monkeypatch):
    # Seen live with qwen2.5:3b: the model returned the prompt's placeholder with a valid citation.
    real = graph.llm._fake

    def echo(messages, purpose):
        if purpose == "answer":
            return json.dumps({"answer": "<answer, or null if not in the chunks>", "citations": ["C1"], "confidence": 1.0})
        return real(messages, purpose)

    monkeypatch.setattr(graph.llm, "_fake", echo)
    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    st = await graph.run_task("u1", "What is the payment due date?", ["inv.pdf"])
    assert st["status"] == "not_found" and st["answer"] is None and st["confidence"] == 0.0


@pytest.mark.anyio
async def test_unsure_classification_falls_back_to_qa(isolated_settings, monkeypatch):
    real = graph.llm._fake

    def unsure(messages, purpose):
        if purpose == "classify":
            return json.dumps({"workflow": "extract", "confidence": 0.4})
        return real(messages, purpose)

    monkeypatch.setattr(graph.llm, "_fake", unsure)
    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    st = await graph.run_task("u1", "What is the payment due date?", ["inv.pdf"])
    assert st["workflow"] == "qa" and st["status"] == "answered"


def test_supported_requires_overlap_with_cited_text():
    chunk = ["Payment due date: 15 January 2027 Total: 125.00 EGP"]
    assert graph._supported("The payment due date is 15 January 2027.", chunk)
    assert not graph._supported("<answer, or null if not in the chunks>", chunk)
    assert not graph._supported("The invoice was paid in March 2025 by wire transfer.", chunk)


def test_graph_shape_is_classify_plan_execute_report():
    nodes = set(graph.build_graph().get_graph().nodes)
    assert {"classify", "plan", "execute", "report"} <= nodes
