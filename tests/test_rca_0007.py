"""RCA 0007: reproductions of the failure mechanisms behind the Qwen 2.5 3B dev failures at 2c6bccd.

Same approach as tests/test_rca_0006.py: the fake model stands in for the answer the results file points at
(results/dev_qwen2.5-3b_2c6bccd_20261219_122710.json), and each test asserts the code's *current* behaviour.
The team chose ADR 0005 option A (keep Qwen, add the two missing checks), so the Q1 and Q2 tests now assert the
fixed behaviour; each says what the code did before the fix, which is what the results file shows.
"""
import json
import shutil

import pytest

from agent import graph, llm
from common.config import get_settings
from evaluation import run_eval
from mcp_server import tools
from mcp_server.retrieval import search

DOCS = run_eval.DATASET / "dev" / "docs"


def _upload(user: str, src: str) -> str:
    path = DOCS / src
    dest = get_settings().upload_dir / user / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    r = tools.parse_document({"user_id": user, "filename": path.name})
    assert r.ok, r.error
    return r.data["doc_id"]


# ------------------------------------------------- DOC_016/017/018/032/034/035: identifiers come back null

@pytest.mark.parametrize("src,kind,ids,printed", [
    ("S17/inv_17.docx", "invoice", ("invoice_number", "po_number"), ("INVOICE INV-2376", "PO number: PO-3335")),
    ("S28/grn_28.pdf", "delivery_receipt", ("receipt_number", "po_number"), ("DELIVERY RECEIPT GRN-857", "PO number: PO-4439")),
])
def test_identifiers_the_model_left_out_are_read_from_the_document(isolated_settings, monkeypatch, src, kind, ids, printed):
    """Before the fix: an answer without the identifiers passed validation on the first try with both fields
    null, confidence 0.95, no escalation (the Qwen rows). Now they are read from the labelled or title line and
    the change is reported."""
    doc = _upload("u", src)
    text = " ".join(h.text for h in search(get_settings().db_path, "u", " ".join(printed), 5))
    assert all(p in text for p in printed)
    real = llm._fake

    def without_ids(m, p):
        out = real(m, p)
        if p == "extract":
            d = json.loads(out)
            for k in ids:
                d.pop(k, None)
            return json.dumps(d)
        return out
    monkeypatch.setattr(llm, "_fake", without_ids)
    r = tools.extract_fields({"user_id": "u", "doc_id": doc, "kind": kind})
    assert r.ok, r.error
    for k, p in zip(ids, printed):
        assert r.data["fields"][k] and r.data["fields"][k] in p
        assert any(c.startswith(f"{k}: ") and "the model left it out" in c for c in r.data["corrections"])
    assert r.data["valid"] and r.data["missing"] == []
    assert graph._extraction_confidence(r.data) >= graph.ESCALATE_BELOW_CONFIDENCE


def test_misnamed_identifier_keys_are_also_recovered(isolated_settings, monkeypatch):
    """Unknown keys are ignored by the schema ("invoice_no"); the printed values now fill the real fields."""
    doc = _upload("u", "S17/inv_17.docx")
    real = llm._fake

    def renamed(m, p):
        out = real(m, p)
        if p == "extract":
            d = json.loads(out)
            d["invoice_no"], d["po_no"] = d.pop("invoice_number", None), d.pop("po_number", None)
            return json.dumps(d)
        return out
    monkeypatch.setattr(llm, "_fake", renamed)
    r = tools.extract_fields({"user_id": "u", "doc_id": doc, "kind": "invoice"})
    assert r.ok and r.data["valid"]
    assert (r.data["fields"]["invoice_number"], r.data["fields"]["po_number"]) == ("INV-2376", "PO-3335")


def test_an_identifier_printed_nowhere_is_left_out_and_a_wrong_one_is_corrected(isolated_settings, monkeypatch):
    doc = _upload("u", "S17/inv_17.docx")
    real = llm._fake

    def wrong(m, p):
        out = real(m, p)
        if p == "extract":
            d = json.loads(out)
            d["invoice_number"], d["po_number"] = "INV-9999", "PO-3335"
            return json.dumps(d)
        return out
    monkeypatch.setattr(llm, "_fake", wrong)
    r = tools.extract_fields({"user_id": "u", "doc_id": doc, "kind": "invoice"})
    assert r.data["fields"]["invoice_number"] == "INV-2376"
    assert any("the model read INV-9999" in c for c in r.data["corrections"])


# ------------------------------------------------- DOC_023: a critical requirement wrongly "satisfied"

@pytest.mark.parametrize("title_context", [False, True])
def test_doc_023_the_contradicting_clause_was_in_the_evidence(isolated_settings, title_context):
    """Retrieval is not the cause, and ADR 0004 does not change it: with or without the title line, the
    evidence holds the 30-day delivery clause that contradicts the 14-day requirement."""
    _upload("u", "S22/contract_22.docx")
    hits = search(get_settings().db_path, "u", "the supplier must deliver all goods within 14 days of the order date",
                  3, title_context=title_context)
    assert any("deliver all goods within 30 days of the order date" in h.text for h in hits)


def test_a_satisfied_verdict_that_contradicts_the_cited_numbers_becomes_unclear(isolated_settings, monkeypatch):
    """Before the fix the model's "satisfied" stood (the Qwen row). Now 14 days against a cited 30-day clause is
    "not confirmed": unclear, with both numbers in the reason; a critical unclear requirement escalates."""
    _upload("u", "S22/contract_22.docx")
    real = llm._fake
    answer = json.dumps({"status": "satisfied", "confidence": 0.9, "evidence": ["E1"], "reason": "delivery clause"})
    monkeypatch.setattr(llm, "_fake", lambda m, p: answer if p == "check_requirement" else real(m, p))
    r = tools.check_requirements({"user_id": "u", "requirements": [
        {"text": "the supplier must deliver all goods within 14 days of the order date", "critical": True},
        {"text": "termination needs 90 days written notice", "critical": False}]})
    assert r.ok, r.error
    delivery, termination = r.data["results"]
    assert delivery["status"] == "unclear" and delivery["confidence"] <= 0.5
    assert "14 day" in delivery["reason"] and "30 day" in delivery["reason"]
    assert termination["status"] == "satisfied"          # 90 days is in the cited clause: no clash
