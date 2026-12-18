"""Task B5 (C9): hallucination tests. The guards, not the model, must stop invented answers:
- a question whose answer is in no document ends as not_found, with no citation;
- an answer that cites a chunk id that was never retrieved is dropped (no citation, no claim);
- an answer whose numbers are not in the cited text is dropped by verify;
- a finding whose chunk ids do not exist is dropped by verify.

The "liar" model below always answers confidently with a made-up value and a citation, which is the worst
case for a real model. Every test runs on the generated dev documents, never on held-out ones.
"""
import json
import shutil

import pytest

from agent import graph
from evaluation.generate import DATASET
from mcp_server.server import mcp

DEV_DOCS = DATASET / "dev" / "docs"

# Not printed in any generated document (no IBAN, bank, phone, email, signature name or tax id)
NOT_IN_DOCUMENT = [
    ("What is the IBAN of the supplier's bank account?", "EG380019000500000000263180002"),
    ("What is the supplier's phone number?", "+20 2 2795 1234"),
    ("Which bank should the payment be sent to?", "National Bank of Egypt, account 1002003004"),
    ("What is the supplier's tax registration number?", "Tax id 512-337-904"),
    ("Who signed the invoice for the supplier?", "Signed by Ahmed Hassan, 4 March 2026"),
]


@pytest.fixture(autouse=True)
def in_process_mcp(monkeypatch):
    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _upload(tmp, user: str, set_id: str, name: str) -> None:
    folder = tmp / "uploads" / user
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(DEV_DOCS / set_id / name, folder / name)


def _liar(monkeypatch, answer: str, citations: list[str]):
    real = graph.llm._fake

    def fake(messages, purpose):
        if purpose == "answer":
            return json.dumps({"answer": answer, "citations": citations, "confidence": 0.95})
        return real(messages, purpose)

    monkeypatch.setattr(graph.llm, "_fake", fake)


@pytest.mark.anyio
@pytest.mark.parametrize("question,made_up", NOT_IN_DOCUMENT)
async def test_made_up_answer_to_a_question_not_in_the_document_is_dropped(isolated_settings, monkeypatch,
                                                                          question, made_up):
    _upload(isolated_settings, "u1", "S01", "inv_01.pdf")
    _liar(monkeypatch, made_up, ["C1"])   # a real, retrieved chunk id, but the value is not in it
    st = await graph.run_task("u1", question, ["inv_01.pdf"])
    assert st["status"] == "not_found", st.get("answer")
    assert st["answer"] is None and not st.get("citations") and st["confidence"] == 0.0


@pytest.mark.anyio
async def test_answer_citing_a_chunk_that_was_never_retrieved_is_dropped(isolated_settings, monkeypatch):
    _upload(isolated_settings, "u1", "S02", "inv_02.pdf")
    truth = json.loads((DEV_DOCS / "S02" / "expected.json").read_text())
    total = truth["documents"]["inv_02.pdf"]["fields"]["total"]
    _liar(monkeypatch, f"The total is {total}.", ["C99", "other_user_doc_c0"])   # right value, invented ids
    st = await graph.run_task("u1", "What is the total amount due?", ["inv_02.pdf"])
    assert st["status"] == "not_found" and st["answer"] is None and not st.get("citations")


@pytest.mark.anyio
async def test_answer_without_any_citation_is_dropped(isolated_settings, monkeypatch):
    _upload(isolated_settings, "u1", "S02", "inv_02.pdf")
    _liar(monkeypatch, "The payment is due on 1 January 2027.", [])
    st = await graph.run_task("u1", "What is the payment due date?", ["inv_02.pdf"])
    assert st["status"] == "not_found" and st["answer"] is None


@pytest.mark.anyio
async def test_supported_answer_is_kept(isolated_settings, monkeypatch):
    """Control: the same liar mechanism with a true value passes, so the tests above are not vacuous."""
    _upload(isolated_settings, "u1", "S02", "inv_02.pdf")
    truth = json.loads((DEV_DOCS / "S02" / "expected.json").read_text())
    inv = truth["documents"]["inv_02.pdf"]["fields"]
    from datetime import date
    d = date.fromisoformat(inv["due_date"])
    _liar(monkeypatch, f"Payment due date: {d.day} {d:%B %Y}", ["C1"])
    st = await graph.run_task("u1", "What is the payment due date?", ["inv_02.pdf"])
    assert st["status"] == "answered" and st["citations"]


@pytest.mark.anyio
async def test_question_with_no_matching_text_is_not_found_with_the_default_model(isolated_settings):
    _upload(isolated_settings, "u1", "S19", "contract_19.pdf")
    st = await graph.run_task("u1", "zzqv quokka xylophone?", ["contract_19.pdf"])
    assert st["status"] == "not_found" and st["answer"] is None and not st.get("citations")


@pytest.mark.anyio
async def test_finding_with_invented_chunk_ids_is_dropped_by_verify():
    state = {
        "workflow": "compare", "status": "running", "request": "compare", "autonomy_mode": "agent",
        "evidence": [{"chunk_id": "d_1_c0", "text": "Invoice unit price 12.50, PO unit price 12.00"}],
        "findings": [
            {"type": "unit_price_mismatch", "field": "unit_price", "left": "12.50", "right": "12.00",
             "confidence": 0.9, "chunk_ids": ["d_1_c0"], "message": "kept: cites a real chunk"},
            {"type": "total_mismatch", "field": "total", "left": "999.00", "right": "100.00",
             "confidence": 0.9, "chunk_ids": ["d_9_c7"], "message": "invented chunk id"},
            {"type": "supplier_mismatch", "field": "supplier", "left": "A", "right": "B",
             "confidence": 0.9, "chunk_ids": [], "message": "no citation"},
        ],
        "requirements": [], "errors": [], "tool_calls": [], "steps": 0,
    }
    out = await graph.verify(state)
    assert [f["message"] for f in out["findings"]] == ["kept: cites a real chunk"]
    assert sum("finding dropped" in e for e in out["errors"]) == 2


def test_scoring_counts_a_hallucinated_answer():
    """The eval reports a hallucination rate: an answer to a not-found question, or a number in the
    answer that its cited text does not contain."""
    from evaluation.scoring import hallucinated

    assert hallucinated({"status": ["not_found"]}, {"status": "answered", "answer": "EG38 0019", "evidence": []})
    assert hallucinated({"status": ["answered"]},
                        {"status": "answered", "answer": "Total 1,250.00", "evidence": [{"text": "Total: 1,200.00"}]})
    assert not hallucinated({"status": ["answered"]},
                            {"status": "answered", "answer": "Total 1,200.00", "evidence": [{"text": "Total: 1,200.00 EGP"}]})
    assert not hallucinated({"status": ["not_found"]}, {"status": "not_found", "answer": None})
