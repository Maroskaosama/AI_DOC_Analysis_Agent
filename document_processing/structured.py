"""Deterministic reading of the labelled text our parsers produce.

The PDF, DOCX and XLSX parsers write table rows as "Description: x | SKU: y | Qty: 3 | Unit price: 1.50 |
Line total: 4.50" and key-value lines as "Subtotal: 19,661.66". Those values can be read without a model, so
extract_fields uses them to check (and, where printed, correct) the amounts a model extracted, and as a fallback
when the model's output is unusable. Free text without labels is still the model's job.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_LABELS = {
    "invoice_number": ("invoice number", "invoice no", "invoice #"),
    "po_number": ("po number", "po no", "po #", "purchase order number", "po reference"),
    "receipt_number": ("receipt number", "grn number", "delivery note number"),
    "supplier": ("supplier", "vendor", "seller"),
    "buyer": ("buyer", "customer", "bill to"),
    "currency": ("currency",),
    "invoice_date": ("invoice date",),
    "due_date": ("payment due date", "due date"),
    "order_date": ("order date",),
    "delivery_date": ("delivery date",),
    "received_date": ("received date", "date received"),
    "subtotal": ("subtotal", "sub total"),
    "discount": ("discount", "overall discount"),
    "tax": ("tax", "vat"),
    "total": ("total", "grand total", "total amount"),
}
_HEADINGS = {"invoice_number": "invoice", "po_number": "purchase order", "receipt_number": "delivery receipt"}
_ITEM = re.compile(
    r"item:\s*(?P<d>.+?)\s+qty\s+(?P<q>[\d.,]+)(?:\s+unit price\s+(?P<p>[\d.,]+))?(?:\s+\w{3})?(?:\s+line total\s+(?P<t>[\d.,]+))?",
    re.I,
)
_ROW_KEYS = {"description": ("description", "item"), "sku": ("sku", "code"), "quantity": ("qty", "quantity"),
             "unit_price": ("unit price", "price"), "line_total": ("line total", "amount", "total")}


def rule_extract(doc: str, wanted: list[str] | None = None) -> dict:
    """Fields from 'Label: value' lines and labelled table rows, as printed (strings). Used by the fake model
    and as the deterministic fallback when a real model's extraction output is unusable."""
    out: dict = {}
    lines: list[dict] = []
    for raw in doc.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _ITEM.search(line):
            lines.append({"description": m["d"].strip(), "quantity": m["q"], "unit_price": m["p"], "line_total": m["t"]})
            continue
        if "|" in line:  # a table row from the parser: "Description: x | Qty: 10 | Unit price: 12.5"
            cells = dict(_split_label(c) for c in line.split("|") if ":" in c)
            row = {k: next((cells[a] for a in aliases if a in cells), None) for k, aliases in _ROW_KEYS.items()}
            if row["description"] and row["quantity"]:
                lines.append(row)
            continue
        low = line.lower()
        for field, heading in _HEADINGS.items():
            if low.startswith(heading + " ") and ":" not in line and field not in out:
                out[field] = line[len(heading):].strip()
        if ":" in line:
            label, value = _split_label(line)
            for field, aliases in _LABELS.items():
                if label in aliases and field not in out:
                    out[field] = value
                    if field == "total" and (cur := re.search(r"\b([A-Z]{3})\b", value)):
                        out.setdefault("currency", cur.group(1))
    out["lines"] = lines
    return {k: out.get(k) for k in wanted} if wanted else out


def _split_label(text: str) -> tuple[str, str]:
    label, _, value = text.partition(":")
    return label.strip().lower(), value.strip()


AMOUNT_FIELDS = ("subtotal", "discount", "tax", "total")
TEXT_FIELDS = ("invoice_number", "po_number", "receipt_number", "currency")   # grounded like amounts (RCA 0007)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][\w\-/.#]{0,62}$")


def looks_like_identifier(v: str) -> bool:
    """A document number such as INV-2376, PO-3335 or GRN-857: one token with at least one digit. Keeps a
    heading like "Invoice for services" from being read as an invoice number."""
    return bool(_IDENTIFIER.match(v)) and any(ch.isdigit() for ch in v)


def labelled_text_fields(doc: str) -> dict[str, str]:
    """Identifiers and currency printed as "Label: value" or a "INVOICE INV-2376" title line, as printed."""
    found = rule_extract(doc, list(TEXT_FIELDS))
    out = {}
    for k, v in found.items():
        v = (v or "").strip()
        if not v:
            continue
        if k == "currency":
            v = v.split()[0]
        elif not looks_like_identifier(v):
            continue
        out[k] = v
    return out


def appears_in(value: str, doc: str) -> bool:
    """The value is printed in the document as a whole token (case and spacing ignored): "PO-48" is not found
    inside "PO-4825", nor "LE" inside "LED"."""
    norm = lambda s: " ".join(s.lower().split())  # noqa: E731
    v = norm(value or "")
    if not v:
        return False
    left = r"(?<![\w-])" if v[0].isalnum() else ""
    right = r"(?![\w-])" if v[-1].isalnum() else ""
    return re.search(left + re.escape(v) + right, norm(doc)) is not None
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def table_rows(doc: str) -> list[dict]:
    """Line items from labelled table rows (and "Item: x Qty n Unit price p" lines), values as printed."""
    return rule_extract(doc, ["lines"]).get("lines") or []


def labelled_amounts(doc: str) -> dict[str, str]:
    """Subtotal, discount, tax and total printed as "Label: value" lines outside the table rows."""
    found = rule_extract(doc, list(AMOUNT_FIELDS))
    return {k: v for k, v in found.items() if v not in (None, "")}


def to_decimal(v) -> Decimal | None:
    if v is None:
        return None
    s = re.sub(r"[^\d.\-]", "", str(v).replace(",", ""))
    try:
        return Decimal(s) if s not in ("", "-", ".") else None
    except InvalidOperation:
        return None


def numbers_in(doc: str) -> set[Decimal]:
    """Every number printed in the text, as absolute values (a discount may be printed -130.00 or 130.00)."""
    out = set()
    for m in _NUMBER.findall(doc):
        d = to_decimal(m)
        if d is not None:
            out.add(abs(d))
    return out
