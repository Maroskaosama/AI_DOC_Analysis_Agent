"""RCA 0008: the M3 dev run (Qwen 2.5 3B, commit 2daba53, Colab T4) - DOC_009 regression evidence.

Same approach as tests/test_rca_0006.py and 0007: the fake model stands in for the answer the results file points
at (results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json); the tests assert the code's current behaviour.
"""
import json
import shutil

from agent import graph, llm
from common.config import get_settings
from evaluation import run_eval
from mcp_server import tools

DOCS = run_eval.DATASET / "dev" / "docs"


def _upload(user: str, src: str) -> str:
    path = DOCS / src
    dest = get_settings().upload_dir / user / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    r = tools.parse_document({"user_id": user, "filename": path.name})
    assert r.ok, r.error
    return r.data["doc_id"]


def test_doc_009_currency_and_total_are_grounded_on_both_documents_so_only_supplier_can_be_missing(isolated_settings, monkeypatch):
    """compare_documents raises missing_field only for supplier, currency or total. Both documents print all
    three; currency and total are taken from the printed text whatever the model says, so a missing_field here
    can only mean the model left the supplier out of one extraction (supplier is not grounded)."""
    inv, grn = _upload("u", "S09/inv_09.pdf"), _upload("u", "S09/grn_09.pdf")
    real = llm._fake

    def blank(m, p):
        out = real(m, p)
        if p == "extract":
            d = json.loads(out)
            d["currency"], d["total"] = None, None
            return json.dumps(d)
        return out
    monkeypatch.setattr(llm, "_fake", blank)
    for doc, kind in ((inv, "invoice"), (grn, "delivery_receipt")):
        r = tools.extract_fields({"user_id": "u", "doc_id": doc, "kind": kind})
        assert r.data["fields"]["currency"] == "EGP" and r.data["fields"]["total"] is not None
        assert r.data["fields"]["supplier"] == "Alexandria Paper Mills"     # printed: "Supplier: ..."


def test_doc_009_a_supplier_left_out_of_one_extraction_gives_missing_field_and_low_confidence(isolated_settings, monkeypatch):
    """The M3 row: an extra missing_field finding and a low_confidence escalation. Reproduced by an extraction
    answer without the supplier for the receipt only: the finding has confidence 0.6, under the 0.7 escalation
    threshold, and nothing fills the supplier from the printed "Supplier:" line."""
    inv, grn = _upload("u", "S09/inv_09.pdf"), _upload("u", "S09/grn_09.pdf")
    real = llm._fake

    def no_supplier_on_receipt(m, p):
        out = real(m, p)
        if p == "extract" and "delivery receipt" in m[-1]["content"][:80]:
            d = json.loads(out)
            d["supplier"] = None
            return json.dumps(d)
        return out
    monkeypatch.setattr(llm, "_fake", no_supplier_on_receipt)
    assert tools.extract_fields({"user_id": "u", "doc_id": inv, "kind": "invoice"}).data["fields"]["supplier"]
    r = tools.extract_fields({"user_id": "u", "doc_id": grn, "kind": "delivery_receipt"})
    assert r.data["fields"]["supplier"] is None and r.data["valid"]
    c = tools.compare_documents({"user_id": "u", "left_doc_id": inv, "right_doc_id": grn})
    assert c.ok, c.error
    (f,) = [f for f in c.data["findings"] if f["type"] == "missing_field"]
    assert f["field"] == "supplier" and f["confidence"] < graph.ESCALATE_BELOW_CONFIDENCE
