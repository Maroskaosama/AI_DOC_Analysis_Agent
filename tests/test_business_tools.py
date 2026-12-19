"""Phase 1 tools: extract_fields, calculate_totals, compare_documents, check_requirements, record_decision.

Happy paths, adversarial paths (other users, missing steps, bad model output, forged approvals)
and the structured errors the agent relies on. Uses the fake model, so no Ollama is needed.
"""
import json
from decimal import Decimal

import pytest

from agent import llm
from common import approval
from common.config import get_settings
from common.db import connect
from common.schemas import ErrorCode
from mcp_server import tools

INVOICE = ["INVOICE INV-1001", "PO number: PO-77", "Supplier: Nile Office Supplies Ltd",
           "Item: A4 paper boxes Qty 10 Unit price 12.50 EGP Line total 125.00",
           "Item: Stapler Qty 2 Unit price 30.00 EGP Line total 60.00",
           "Tax: 0", "Total: 185.00 EGP"]
PO = ["PURCHASE ORDER PO-77", "Supplier: Nile Office Supplies Ltd",
      "Item: A4 paper boxes Qty 10 Unit price 12.00 EGP Line total 120.00",
      "Item: Stapler Qty 2 Unit price 30.00 EGP Line total 60.00",
      "Total: 180.00 EGP"]


def _pdf(tmp, user, name, lines, page2=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    path = tmp / "uploads" / user / name
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    for i, line in enumerate(lines):
        c.drawString(50, 800 - 20 * i, line)
    if page2:
        c.showPage()
        c.drawString(50, 800, page2)
    c.save()
    return tools.parse_document({"user_id": user, "filename": name}).data["doc_id"]


def _extract(user, doc_id, kind):
    r = tools.extract_fields({"user_id": user, "doc_id": doc_id, "kind": kind})
    assert r.ok, r.error
    return r.data


def _chunk_text(chunk_id):
    with connect(get_settings().db_path) as conn:
        return conn.execute("SELECT text FROM chunks WHERE chunk_id=?", (chunk_id,)).fetchone()["text"]


# ---------------- extract_fields ----------------

def test_extract_fields_returns_validated_invoice(isolated_settings):
    doc = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)
    out = _extract("u1", doc, "invoice")
    f = out["fields"]
    assert f["invoice_number"] == "INV-1001" and f["po_number"] == "PO-77" and f["currency"] == "EGP"
    assert f["total"] == "185.00" and len(f["lines"]) == 2 and f["lines"][0]["unit_price"] == "12.50"
    assert out["valid"] and out["attempts"] == 1 and out["missing"] == []


def test_extract_reports_missing_fields_instead_of_guessing(isolated_settings):
    doc = _pdf(isolated_settings, "u1", "note.pdf", ["Supplier: Nile Office Supplies Ltd", "Thank you for your business"])
    out = _extract("u1", doc, "invoice")
    assert out["fields"]["total"] is None
    assert set(out["missing"]) == {"invoice_number", "currency", "lines", "total"}


def test_extract_retries_once_with_the_validation_errors(isolated_settings, monkeypatch):
    doc = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)
    real, prompts_seen = llm._fake, []

    def flaky(messages, purpose):
        if purpose == "extract":
            prompts_seen.append(messages[-1]["content"])
            if len(prompts_seen) == 1:
                return json.dumps({"total": "about two hundred", "lines": []})
        return real(messages, purpose)

    monkeypatch.setattr(llm, "_fake", flaky)
    out = _extract("u1", doc, "invoice")
    assert out["attempts"] == 2 and out["valid"] and out["fields"]["total"] == "185.00"
    assert "invalid" in prompts_seen[1] and "total" in prompts_seen[1]  # the retry names the bad field


def test_extract_returns_partial_result_when_retry_also_fails(isolated_settings, monkeypatch):
    # Free text without "Label: value" amounts or item rows, so nothing can be read deterministically and the
    # partial-validation path is what decides (labelled documents: tests/test_extraction_grounding.py).
    doc = _pdf(isolated_settings, "u1", "inv.pdf", ["INVOICE 9", "Nile Office Supplies Ltd sends ten boxes of paper."])
    bad = {"supplier": "Nile Office Supplies Ltd", "total": "lots", "currency": "Egyptian pounds",
           "lines": [{"description": "Paper", "quantity": 10}, {"description": "Bad", "quantity": -1}]}
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps(bad) if p == "extract" else "{}")
    out = _extract("u1", doc, "invoice")
    assert not out["valid"] and out["attempts"] == 2
    assert out["fields"]["supplier"] == "Nile Office Supplies Ltd"           # good fields kept
    assert out["fields"]["total"] is None and out["fields"]["currency"] is None  # bad ones dropped, not guessed
    assert [ln["description"] for ln in out["fields"]["lines"]] == ["Paper"]
    assert {"total", "currency", "lines[1]"} <= set(out["invalid"])
    assert "line 2 (Bad) quantity: Input should be greater than 0" in out["invalid_details"]


def test_model_failure_is_a_retryable_tool_error(isolated_settings, monkeypatch):
    doc = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)

    class APITimeoutError(Exception):
        pass

    def boom(*a, **k):
        raise APITimeoutError("slow")

    monkeypatch.setattr(llm, "complete", boom)
    r = tools.extract_fields({"user_id": "u1", "doc_id": doc, "kind": "invoice"})
    assert r.error.code == ErrorCode.TIMEOUT and r.error.retryable


def test_extract_rejects_unknown_kind_and_other_users_documents(isolated_settings):
    doc = _pdf(isolated_settings, "alice", "inv.pdf", INVOICE)
    assert tools.extract_fields({"user_id": "alice", "doc_id": doc, "kind": "passport"}).error.code == ErrorCode.VALIDATION
    r = tools.extract_fields({"user_id": "bob", "doc_id": doc, "kind": "invoice"})
    assert r.error.code == ErrorCode.NOT_FOUND and not r.error.retryable


def test_extract_fault_injection(isolated_settings):
    (isolated_settings / "faults.json").write_text(json.dumps({"extract_fields": "error"}))
    r = tools.extract_fields({"user_id": "u1", "doc_id": "d_x", "kind": "invoice"})
    assert r.error.code == ErrorCode.INTERNAL and r.error.retryable


# ---------------- calculate_totals ----------------

def test_calculate_totals_needs_extraction_first(isolated_settings):
    doc = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)
    r = tools.calculate_totals({"user_id": "u1", "doc_id": doc})
    assert r.error.code == ErrorCode.NOT_FOUND and "extract_fields" in r.error.message


def test_calculate_totals_agrees_with_a_correct_invoice(isolated_settings):
    doc = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)
    _extract("u1", doc, "invoice")
    out = tools.calculate_totals({"user_id": "u1", "doc_id": doc}).data
    assert out["computed_total"] == "185.00" and out["complete"] and out["findings"] == []


def test_calculate_totals_flags_wrong_line_and_grand_total_with_evidence(isolated_settings):
    lines = INVOICE[:4] + ["Item: Stapler Qty 2 Unit price 30.00 EGP Line total 70.00", "Tax: 0", "Total: 210.00 EGP"]
    doc = _pdf(isolated_settings, "u1", "inv.pdf", lines)
    _extract("u1", doc, "invoice")
    out = tools.calculate_totals({"user_id": "u1", "doc_id": doc}).data
    by_field = {f["field"]: f for f in out["findings"]}
    assert by_field["line_total"]["left"] == "70.00" and by_field["line_total"]["right"] == "60.00"
    total = by_field["total"]
    assert total["type"] == "arithmetic_error" and total["severity"] == "critical"  # 210 vs 195 = 7.7%
    assert total["chunk_ids"] and "210.00" in _chunk_text(total["chunk_ids"][0])


# ---------------- compare_documents ----------------

def test_compare_invoice_vs_po_finds_price_and_total_mismatch_with_citations(isolated_settings):
    inv = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)
    po = _pdf(isolated_settings, "u1", "po.pdf", PO)
    _extract("u1", inv, "invoice")
    _extract("u1", po, "purchase_order")
    out = tools.compare_documents({"user_id": "u1", "left_doc_id": inv, "right_doc_id": po}).data
    by_type = {f["type"]: f for f in out["findings"]}
    assert set(by_type) == {"unit_price_mismatch", "total_mismatch"}  # same supplier, PO ref, stapler line
    price = by_type["unit_price_mismatch"]
    assert (price["left"], price["right"], price["line"]) == ("12.50", "12.00", "A4 paper boxes")
    assert by_type["total_mismatch"]["severity"] == "critical"  # 185 vs 180 = 2.8% > 1%
    for f in out["findings"]:
        assert len(f["chunk_ids"]) == 2 and f["confidence"] >= 0.9  # evidence from both documents
    assert "12.50" in _chunk_text(price["chunk_ids"][0]) and "12.00" in _chunk_text(price["chunk_ids"][1])
    assert out["matched_lines"] == 2


def test_compare_flags_supplier_currency_and_missing_lines(isolated_settings):
    inv_lines = ["INVOICE INV-2", "Supplier: Delta Trading Co", "Item: A4 paper boxes Qty 10 Unit price 12.00 USD",
                 "Total: 120.00 USD"]
    inv = _pdf(isolated_settings, "u1", "inv.pdf", inv_lines)
    po = _pdf(isolated_settings, "u1", "po.pdf", PO)
    _extract("u1", inv, "invoice")
    _extract("u1", po, "purchase_order")
    out = tools.compare_documents({"user_id": "u1", "left_doc_id": inv, "right_doc_id": po}).data
    types = {f["type"]: f for f in out["findings"]}
    assert types["supplier_mismatch"]["severity"] == "critical"
    assert types["currency_mismatch"]["left"] == "USD"
    assert types["missing_line"]["line"] == "Stapler"


def test_supplier_suffixes_and_case_do_not_count_as_a_mismatch(isolated_settings):
    inv = _pdf(isolated_settings, "u1", "inv.pdf", [INVOICE[0], "Supplier: NILE OFFICE SUPPLIES", *INVOICE[3:]])
    po = _pdf(isolated_settings, "u1", "po.pdf", ["PURCHASE ORDER PO-77", "Supplier: Nile Office Supplies Ltd.", *INVOICE[3:]])
    _extract("u1", inv, "invoice")
    _extract("u1", po, "purchase_order")
    out = tools.compare_documents({"user_id": "u1", "left_doc_id": inv, "right_doc_id": po}).data
    assert out["findings"] == []


def test_compare_input_and_isolation_errors(isolated_settings):
    inv = _pdf(isolated_settings, "alice", "inv.pdf", INVOICE)
    _extract("alice", inv, "invoice")
    same = tools.compare_documents({"user_id": "alice", "left_doc_id": inv, "right_doc_id": inv})
    assert same.error.code == ErrorCode.VALIDATION
    other = tools.compare_documents({"user_id": "bob", "left_doc_id": inv, "right_doc_id": "d_other"})
    assert other.error.code == ErrorCode.NOT_FOUND


# ---------------- check_requirements ----------------

def test_check_requirements_satisfied_with_evidence_and_unclear_without(isolated_settings):
    doc = _pdf(isolated_settings, "u1", "contract.pdf", INVOICE, page2="Terms: late payments incur 2% monthly interest.")
    r = tools.check_requirements({"user_id": "u1", "doc_ids": [doc], "requirements": [
        {"text": "late payments incur monthly interest", "critical": True},
        {"text": "goods insured during transport by the supplier", "critical": True},
    ]})
    assert r.ok
    met, unknown = r.data["results"]
    assert met["status"] == "satisfied" and met["critical"] and met["chunk_ids"]
    assert "late payments" in _chunk_text(met["chunk_ids"][0])
    assert unknown["status"] == "unclear"
    assert [e["chunk_id"] for e in r.data["evidence"]] == met["chunk_ids"]


def test_check_requirements_drops_invented_evidence(isolated_settings, monkeypatch):
    doc = _pdf(isolated_settings, "u1", "contract.pdf", INVOICE)
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps(
        {"status": "satisfied", "evidence": ["E9"], "reason": "trust me", "confidence": 0.99}))
    res = tools.check_requirements({"user_id": "u1", "doc_ids": [doc], "requirements": [{"text": "supplier is Nile"}]}).data["results"][0]
    assert res["status"] == "unclear" and res["chunk_ids"] == []  # invented id dropped -> no evidence -> unclear


def test_check_requirements_limits(isolated_settings):
    too_many = [{"text": f"requirement {i}"} for i in range(11)]
    r = tools.check_requirements({"user_id": "u1", "requirements": too_many})
    assert r.error.code == ErrorCode.VALIDATION
    assert tools.check_requirements({"user_id": "u1", "requirements": []}).error.code == ErrorCode.VALIDATION


# ---------------- record_decision (human approval gate) ----------------

DECISION = {"user_id": "alice", "session_id": "s1", "decision": "approve", "subject": "INV-1001 vs PO-77",
            "approver": "alice"}


def test_record_decision_requires_a_token(isolated_settings):
    r = tools.record_decision({**DECISION, "approval_token": ""})
    assert r.error.code == ErrorCode.VALIDATION


def test_forged_or_mismatched_tokens_are_refused(isolated_settings):
    good = approval.issue("alice", "s1", "approve", "INV-1001 vs PO-77")
    cases = [
        "forged.token",
        good[:-4] + "0000",                                              # tampered signature
        approval.issue("bob", "s1", "approve", "INV-1001 vs PO-77"),     # another user
        approval.issue("alice", "s1", "reject", "INV-1001 vs PO-77"),    # another decision
        approval.issue("alice", "s1", "approve", "INV-9999 vs PO-1"),    # another subject
        approval.issue("alice", "s1", "approve", "INV-1001 vs PO-77", ttl_s=-1),  # expired
    ]
    for token in cases:
        r = tools.record_decision({**DECISION, "approval_token": token})
        assert r.error.code == ErrorCode.FORBIDDEN and not r.error.retryable, token


def test_valid_token_records_once_in_the_audit_log(isolated_settings):
    token = approval.issue("alice", "s1", "approve", "INV-1001 vs PO-77")
    r = tools.record_decision({**DECISION, "approval_token": token, "note": "price change agreed by phone"})
    assert r.ok and r.data["decision"] == "approve"
    with connect(get_settings().db_path) as conn:
        row = conn.execute("SELECT actor, action, detail FROM audit_log WHERE audit_id=?", (r.data["audit_id"],)).fetchone()
    assert row["actor"] == "human:alice" and row["action"] == "decision.approve"
    assert "price change agreed" in row["detail"] and token not in row["detail"]  # the token itself is not stored
    replay = tools.record_decision({**DECISION, "approval_token": token})
    assert replay.error.code == ErrorCode.FORBIDDEN and "already used" in replay.error.message


def test_approval_secret_is_generated_in_the_data_dir_not_committed(isolated_settings):
    approval.issue("alice", "s1", "approve", "x")
    secret = isolated_settings / approval.SECRET_FILE
    assert secret.exists() and len(secret.read_text().strip()) == 64


# ---------------- MCP surface ----------------

def test_llm_tools_get_the_longer_timeout(isolated_settings):
    s = get_settings()
    assert s.timeout_for("extract_fields") == s.llm_tool_timeout_s
    assert s.timeout_for("compare_documents") == s.tool_timeout_s


@pytest.mark.anyio
async def test_mcp_server_exposes_typed_tools_and_round_trips_decimals(isolated_settings):
    from mcp import Client

    from agent.mcp_client import call_tool
    from mcp_server.server import mcp

    async with Client(mcp) as client:
        listed = {t.name: t for t in (await client.list_tools()).tools}
    assert {"parse_document", "search_document", "extract_fields", "calculate_totals", "compare_documents",
            "check_requirements", "record_decision"} <= set(listed)
    assert "purchase_order" in json.dumps(listed["extract_fields"].input_schema)  # kind is an enum, not free text
    assert "approve" in json.dumps(listed["record_decision"].input_schema)

    inv = _pdf(isolated_settings, "u1", "inv.pdf", INVOICE)
    po = _pdf(isolated_settings, "u1", "po.pdf", PO)
    for doc, kind in ((inv, "invoice"), (po, "purchase_order")):
        assert (await call_tool("extract_fields", {"user_id": "u1", "doc_id": doc, "kind": kind}, server=mcp)).ok
    r = await call_tool("compare_documents", {"user_id": "u1", "left_doc_id": inv, "right_doc_id": po}, server=mcp)
    assert r.ok and {f["type"] for f in r.data["findings"]} == {"unit_price_mismatch", "total_mismatch"}


# ---------------- discounts (real invoice: Service 100 + Product 500 + Discount -100, subtotal 600, total 500) ----------------

def _doc(**kw):
    from common.schemas import InvoiceSchema

    lines = [{"description": "Service", "quantity": 4, "unit_price": "25.00", "line_total": "100.00"},
             {"description": "Product", "quantity": 1, "unit_price": "500.00", "line_total": "500.00"},
             {"description": "Discount", "quantity": 1, "unit_price": "-100.00", "line_total": "-100.00"}]
    return InvoiceSchema.model_validate({"lines": lines, **kw})


def _rules():
    from mcp_server.business import Rules

    return Rules(price_tolerance=Decimal("0.005"), amount_tolerance=Decimal("0.01"), total_tolerance_pct=Decimal("1.0"))


def test_discount_rows_after_the_subtotal_add_up():
    from mcp_server.business import calculate_totals

    out = calculate_totals(_doc(subtotal="600.00", total="500.00"), _rules())
    assert out["findings"] == [] and out["computed_total"] == Decimal("500.00") and out["discounts"] == Decimal("-100.00")


def test_discount_rows_inside_the_subtotal_add_up():
    from mcp_server.business import calculate_totals

    assert calculate_totals(_doc(subtotal="500.00", total="570.00", tax="70.00"), _rules())["findings"] == []


def test_overall_discount_and_a_wrong_total_is_still_caught():
    from mcp_server.business import calculate_totals

    doc = _doc(subtotal="600.00", total="450.00", discount="50.00")
    assert calculate_totals(doc, _rules())["findings"] == []  # 600 - 100 - 50 = 450
    # seen live with qwen2.5:3b: the -100 row also reported as discount=100; counted once, no false alarm
    assert calculate_totals(_doc(subtotal="600.00", total="500.00", discount="100.00"), _rules())["findings"] == []
    wrong = calculate_totals(_doc(subtotal="600.00", total="600.00"), _rules())["findings"]
    assert [f.field for f in wrong] == ["total"] and wrong[0].right == Decimal("500.00")


def test_discount_row_with_mismatched_signs_is_made_consistent_and_reported():
    from mcp_server.tools import _fix_discount_signs

    doc = _doc()
    doc.lines[2].line_total = Decimal("100.00")  # model slip: price -100 but line total +100
    notes = _fix_discount_signs(doc)
    assert doc.lines[2].line_total == Decimal("-100.00") and len(notes) == 1 and "Discount" in notes[0]
    doc.lines[0].line_total = Decimal("-90.00")  # different size: a real inconsistency, left for calculate_totals
    assert _fix_discount_signs(doc) == [] and doc.lines[0].line_total == Decimal("-90.00")


def _receipt(lines):
    from common.schemas import ReceiptSchema

    return ReceiptSchema.model_validate({"lines": lines, "total": str(sum(Decimal(x["line_total"]) for x in lines))})


def _invoice_with_vat(lines):
    from common.schemas import InvoiceSchema

    net = sum(Decimal(x["line_total"]) for x in lines)
    return InvoiceSchema.model_validate({"lines": lines, "subtotal": str(net), "tax": str(net * Decimal("0.14")),
                                         "total": str(net * Decimal("1.14"))})


def test_receipt_without_vat_is_compared_before_tax():
    from mcp_server.business import compare

    lines = [{"description": "A4 paper boxes", "quantity": 10, "unit_price": "12.00", "line_total": "120.00"},
             {"description": "Blue ink cartridges", "quantity": 5, "unit_price": "8.00", "line_total": "40.00"}]
    out = compare(_invoice_with_vat(lines), _receipt(lines), _rules())
    assert out["total_basis"] == "total before tax"
    assert not [f for f in out["findings"] if f.type.value == "total_mismatch"], "VAT alone must not look like a mismatch"
    assert out["total_difference_pct"] is None


def test_receipt_real_difference_still_flagged_before_tax():
    from mcp_server.business import compare

    inv = [{"description": "Stapler heavy duty", "quantity": 2, "unit_price": "30.00", "line_total": "60.00"}]
    rec = [{"description": "Stapler heavy duty", "quantity": 1, "unit_price": "30.00", "line_total": "30.00"}]
    out = compare(_invoice_with_vat(inv), _receipt(rec), _rules())
    total = [f for f in out["findings"] if f.type.value == "total_mismatch"]
    assert len(total) == 1 and total[0].left == Decimal("60.00") and total[0].right == Decimal("30.00")
    assert "before tax" in total[0].message
    assert any(f.type.value == "quantity_mismatch" for f in out["findings"])


def test_both_documents_with_tax_compare_full_totals():
    from mcp_server.business import compare

    lines = [{"description": "A4 paper boxes", "quantity": 10, "unit_price": "12.00", "line_total": "120.00"}]
    other = [{"description": "A4 paper boxes", "quantity": 10, "unit_price": "12.50", "line_total": "125.00"}]
    out = compare(_invoice_with_vat(other), _invoice_with_vat(lines), _rules())
    total = [f for f in out["findings"] if f.type.value == "total_mismatch"]
    assert out["total_basis"] == "total" and total[0].left == Decimal("142.50")
