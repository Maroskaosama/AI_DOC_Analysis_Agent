"""Shared contracts: valid data passes, messy LLM output is normalized, bad data is rejected."""
import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from common.schemas import (
    DOCUMENT_SCHEMAS,
    Chunk,
    Escalation,
    EscalationReason,
    Finding,
    FindingType,
    InvoiceSchema,
    LineItem,
    POSchema,
    ReceiptSchema,
    RequirementResult,
)

INVOICE = {
    "invoice_number": "INV-1001",
    "po_number": "PO-77",
    "supplier": "Nile Office Supplies Ltd",
    "currency": "EGP",
    "invoice_date": "2026-12-01",
    "due_date": "15 January 2027",
    "lines": [{"description": "A4 paper boxes", "quantity": 10, "unit_price": "12.50"}],
    "tax": "0",
    "total": "125.00",
}


def test_valid_invoice_parses_with_exact_types():
    inv = InvoiceSchema.model_validate(INVOICE)
    assert inv.total == Decimal("125.00") and isinstance(inv.total, Decimal)
    assert inv.due_date == date(2027, 1, 15)
    assert inv.lines[0].unit_price == Decimal("12.50")
    assert inv.missing_fields() == []


@pytest.mark.parametrize(
    "raw, expected",
    [("1,250.00", "1250.00"), ("EGP 125.00", "125.00"), ("125.00 EGP", "125.00"), (12.5, "12.5"), (0.1, "0.1")],
)
def test_money_strings_from_llm_are_normalized(raw, expected):
    assert InvoiceSchema.model_validate({**INVOICE, "total": raw}).total == Decimal(expected)


@pytest.mark.parametrize("raw", ["2027-01-15", "15 January 2027", "15 Jan 2027", "15-Jan-2027", "15/01/2027", "January 15, 2027"])
def test_written_dates_are_parsed(raw):
    assert InvoiceSchema.model_validate({**INVOICE, "due_date": raw}).due_date == date(2027, 1, 15)


@pytest.mark.parametrize("raw, expected", [("egp", "EGP"), ("$", "USD"), ("€", "EUR"), (" usd ", "USD")])
def test_currency_is_normalized(raw, expected):
    assert InvoiceSchema.model_validate({**INVOICE, "currency": raw}).currency == expected


@pytest.mark.parametrize(
    "patch",
    [
        {"total": "about a hundred"},                                     # not a number
        {"due_date": "next Tuesday"},                                     # not a date
        {"currency": "Egyptian pounds"},                                  # not a 3-letter code
        {"tax": "-5"},                                                    # negative tax
        {"lines": [{"description": "Paper", "quantity": 0, "unit_price": 1}]},    # zero quantity
        {"lines": [{"description": "", "quantity": 1}]},                  # empty description
    ],
)
def test_bad_values_are_rejected_with_a_message(patch):
    with pytest.raises(ValidationError) as e:
        InvoiceSchema.model_validate({**INVOICE, **patch})
    assert e.value.errors()  # the messages extract_fields feeds back into its one retry


def test_discount_rows_may_be_negative():
    inv = InvoiceSchema.model_validate({**INVOICE, "lines": [
        *INVOICE["lines"], {"description": "Discount", "quantity": 1, "unit_price": "-100.00", "line_total": "-100.00"}]})
    assert inv.lines[-1].line_total == Decimal("-100.00")
    # seen live: qwen2.5:3b writes the overall discount as -100 too; the amount is kept as 100
    assert InvoiceSchema.model_validate({**INVOICE, "discount": "-100.00"}).discount == Decimal("100.00")


def test_missing_core_fields_are_reported_not_guessed():
    partial = InvoiceSchema.model_validate({"supplier": "Nile Office Supplies Ltd", "total": "125"})
    assert partial.missing_fields() == ["invoice_number", "currency", "lines"]
    assert partial.invoice_number is None


def test_receipt_lines_may_omit_prices():
    r = ReceiptSchema.model_validate(
        {"receipt_number": "GRN-5", "supplier": "Nile", "lines": [{"description": "A4 paper boxes", "quantity": 9}]}
    )
    assert r.lines[0].unit_price is None and r.missing_fields() == []


def test_unknown_llm_fields_are_ignored():
    inv = InvoiceSchema.model_validate({**INVOICE, "bank_iban": "EG00 1234"})
    assert "bank_iban" not in inv.model_dump()


def test_schema_registry_and_json_schema_for_prompts():
    assert DOCUMENT_SCHEMAS == {"invoice": InvoiceSchema, "purchase_order": POSchema, "delivery_receipt": ReceiptSchema}
    props = InvoiceSchema.model_json_schema()["properties"]
    assert {"invoice_number", "lines", "total", "due_date"} <= set(props)


def test_documents_round_trip_through_json_state():
    inv = InvoiceSchema.model_validate(INVOICE)
    dumped = json.loads(json.dumps(inv.model_dump(mode="json")))  # what AgentState stores
    assert InvoiceSchema.model_validate(dumped) == inv


def test_finding_matches_the_eval_case_format():
    f = Finding(
        type="unit_price_mismatch", field="unit_price", line="A4 paper boxes",
        left="12.5", right=12.0, doc_ids=["inv_01", "po_01"], confidence=0.9, chunk_ids=["d1_c0", "d2_c0"],
    )
    assert f.type is FindingType.UNIT_PRICE_MISMATCH and f.is_cited
    assert f.model_dump(mode="json")["type"] == "unit_price_mismatch"
    assert not Finding(type="total_mismatch", confidence=0.5).is_cited


@pytest.mark.parametrize("conf", [-0.1, 1.5])
def test_confidence_must_be_between_0_and_1(conf):
    with pytest.raises(ValidationError):
        Finding(type="total_mismatch", confidence=conf)


def test_unknown_finding_type_is_rejected():
    with pytest.raises(ValidationError):
        Finding(type="looks_suspicious", confidence=0.9)


def test_requirement_verdict_without_evidence_becomes_unclear():
    r = RequirementResult(requirement="Payment within 30 days", status="satisfied", confidence=0.9)
    assert r.status == "unclear" and "no evidence" in r.reason
    cited = RequirementResult(requirement="Payment within 30 days", status="satisfied", confidence=0.9, chunk_ids=["c1"])
    assert cited.status == "satisfied"


def test_requirement_status_is_limited_to_three_values():
    with pytest.raises(ValidationError):
        RequirementResult(requirement="x", status="maybe", confidence=0.5, chunk_ids=["c1"])


def test_escalation_needs_a_reason_and_carries_context():
    with pytest.raises(ValidationError):
        Escalation(reasons=[], summary="?")
    esc = Escalation(
        reasons=[EscalationReason.TOTAL_DIFFERENCE],
        summary="Invoice total is 4% above the PO",
        findings=[Finding(type="total_mismatch", field="total", left="130", right="125", confidence=0.95, chunk_ids=["c1"])],
        evidence=[Chunk(chunk_id="c1", doc_id="d1", filename="inv.pdf", page=1, text="Total: 130.00 EGP")],
    )
    assert esc.model_dump(mode="json")["reasons"] == ["total_difference"]


def test_line_item_floats_do_not_drift():
    assert LineItem(description="x", quantity=3, unit_price=0.1).unit_price * 3 == Decimal("0.3")
