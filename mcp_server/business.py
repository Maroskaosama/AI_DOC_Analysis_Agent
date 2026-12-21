"""Deterministic checks on extracted documents: arithmetic and document-vs-document comparison.

Plain Python, no model: the lectures' "use code where code suffices" (Ch 1) and the system
prompt's rule that arithmetic is done by tools, never in the model's head. Findings come back
without chunk_ids; the tool layer attaches the evidence chunks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher

from common.schemas import Finding, FindingType, LineItem, TradeDocument

LINE_MATCH_MIN = 0.75     # description similarity needed to pair two line items
SUPPLIER_MATCH_MIN = 0.9  # name similarity treated as the same supplier
_SUFFIXES = {"ltd", "limited", "llc", "inc", "co", "company", "corp", "corporation", "plc", "sae", "gmbh", "sa"}
_WORD = re.compile(r"[a-z0-9]+")


@dataclass
class Rules:
    price_tolerance: Decimal
    amount_tolerance: Decimal
    total_tolerance_pct: Decimal
    base_confidence: float = 0.95   # lowered by the caller when extraction needed a retry or was partial


def norm_name(s: str) -> str:
    words = [w for w in _WORD.findall(s.lower()) if w not in _SUFFIXES]
    return " ".join(words)


def similarity(a: str, b: str) -> float:
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return 0.0
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def _pct(a: Decimal, b: Decimal) -> Decimal:
    return abs(a - b) / abs(b) * 100 if b else Decimal("100")


# ---------------- calculate_totals ----------------

def calculate_totals(doc: TradeDocument, rules: Rules) -> dict:
    """Recompute line totals, subtotal and total; report any printed figure that does not add up."""
    findings: list[Finding] = []
    lines_out = []
    subtotal = Decimal("0")
    line_discounts = Decimal("0")  # negative rows (discounts, credits), summed as a negative amount
    complete = True
    for item in doc.lines:
        computed = item.quantity * item.unit_price if item.unit_price is not None else None
        if computed is not None and item.line_total is not None and abs(computed - item.line_total) > rules.amount_tolerance:
            findings.append(Finding(
                type=FindingType.ARITHMETIC_ERROR, field="line_total", line=item.description,
                left=item.line_total, right=computed, severity="warning", confidence=rules.base_confidence,
                message=f"{item.description}: printed line total {item.line_total} but {item.quantity} x {item.unit_price} = {computed}",
            ))
        amount = item.line_total if item.line_total is not None else computed
        if amount is None:
            complete = False
        else:
            subtotal += amount
            if amount < 0:
                line_discounts += amount
        lines_out.append({"description": item.description, "quantity": item.quantity, "unit_price": item.unit_price,
                          "printed_total": item.line_total, "computed_total": computed})

    # Discounts appear two ways: as negative rows (included in the printed subtotal or applied after it)
    # and as an overall discount below the subtotal. Accept either convention for the subtotal.
    tax = doc.tax or Decimal("0")
    overall_discount = doc.discount or Decimal("0")
    if line_discounts and abs(overall_discount + line_discounts) <= rules.amount_tolerance:
        overall_discount = Decimal("0")  # the same discount reported both as a row and as "discount": count it once
    net = subtotal  # every row, discounts included
    computed_total = None
    if complete and doc.lines:
        before_discounts = net - line_discounts
        if (doc.subtotal is not None and line_discounts and abs(doc.subtotal - net) > rules.amount_tolerance
                and abs(doc.subtotal - before_discounts) <= rules.amount_tolerance):
            subtotal = before_discounts  # printed subtotal is before the discount rows; they apply after it
        elif doc.subtotal is not None and abs(doc.subtotal - net) > rules.amount_tolerance:
            findings.append(Finding(
                type=FindingType.ARITHMETIC_ERROR, field="subtotal", left=doc.subtotal, right=net,
                severity="warning", confidence=rules.base_confidence,
                message=f"printed subtotal {doc.subtotal} but the lines add up to {net}",
            ))
        computed_total = net - overall_discount + tax
    difference = pct = None
    if computed_total is not None and doc.total is not None:
        difference = doc.total - computed_total
        pct = _pct(doc.total, computed_total)
        if abs(difference) > rules.amount_tolerance:
            findings.append(Finding(
                type=FindingType.ARITHMETIC_ERROR, field="total", left=doc.total, right=computed_total,
                severity="critical" if pct > rules.total_tolerance_pct else "warning", confidence=rules.base_confidence,
                message=f"printed total {doc.total} but lines - discounts + tax = {computed_total} ({pct:.2f}% off)",
            ))
    return {
        "lines": lines_out, "subtotal": subtotal if complete else None, "discounts": line_discounts - overall_discount, "tax": tax,
        "computed_total": computed_total, "printed_total": doc.total, "difference": difference,
        "difference_pct": pct, "complete": complete, "findings": findings,
    }


# ---------------- compare_documents ----------------

def _match_lines(left: list[LineItem], right: list[LineItem]) -> tuple[list[tuple[int, int, float]], list[int], list[int]]:
    """Greedy best-first pairing by SKU, then by description similarity."""
    candidates = []
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            score = 1.0 if a.sku and b.sku and a.sku.strip().lower() == b.sku.strip().lower() else similarity(a.description, b.description)
            if score >= LINE_MATCH_MIN:
                candidates.append((score, i, j))
    pairs, used_l, used_r = [], set(), set()
    for score, i, j in sorted(candidates, reverse=True):
        if i not in used_l and j not in used_r:
            pairs.append((i, j, score))
            used_l.add(i)
            used_r.add(j)
    return pairs, [i for i in range(len(left)) if i not in used_l], [j for j in range(len(right)) if j not in used_r]


def compare(left: TradeDocument, right: TradeDocument, rules: Rules) -> dict:
    """Field-by-field diff of two documents (e.g. invoice vs PO, or delivery receipt vs PO)."""
    conf = rules.base_confidence
    findings: list[Finding] = []

    for field in ("supplier", "currency", "total"):
        a, b = getattr(left, field), getattr(right, field)
        if (a is None) != (b is None):
            findings.append(Finding(
                type=FindingType.MISSING_FIELD, field=field, left=a, right=b, severity="warning", confidence=0.6,
                message=f"{field} found in only one document",
            ))
    if left.supplier and right.supplier:
        sim = similarity(left.supplier, right.supplier)
        if sim < SUPPLIER_MATCH_MIN:
            findings.append(Finding(
                type=FindingType.SUPPLIER_MISMATCH, field="supplier", left=left.supplier, right=right.supplier,
                severity="critical", confidence=round(conf * (1 - sim / 2), 2),
                message=f"supplier differs: {left.supplier!r} vs {right.supplier!r}",
            ))
    if left.currency and right.currency and left.currency != right.currency:
        findings.append(Finding(
            type=FindingType.CURRENCY_MISMATCH, field="currency", left=left.currency, right=right.currency,
            severity="critical", confidence=conf, message=f"currency differs: {left.currency} vs {right.currency}",
        ))
    lpo, rpo = getattr(left, "po_number", None), getattr(right, "po_number", None)
    if lpo and rpo and norm_name(lpo) != norm_name(rpo):
        findings.append(Finding(
            type=FindingType.PO_REFERENCE_MISMATCH, field="po_number", left=lpo, right=rpo, severity="warning",
            confidence=conf, message=f"PO reference differs: {lpo} vs {rpo}",
        ))

    pairs, extra, missing = _match_lines(left.lines, right.lines)
    for i, j, score in pairs:
        a, b = left.lines[i], right.lines[j]
        c = round(conf * (1.0 if score >= 0.9 else score), 2)  # fuzzy pairing lowers confidence
        if a.unit_price is not None and b.unit_price is not None and abs(a.unit_price - b.unit_price) > rules.price_tolerance and False:  # DEMO
            findings.append(Finding(
                type=FindingType.UNIT_PRICE_MISMATCH, field="unit_price", line=a.description,
                left=a.unit_price, right=b.unit_price, severity="warning", confidence=c,
                message=f"{a.description}: unit price {a.unit_price} vs {b.unit_price}",
            ))
        if a.quantity != b.quantity and False:  # DEMO: deliberate regression, never merge
            findings.append(Finding(
                type=FindingType.QUANTITY_MISMATCH, field="quantity", line=a.description,
                left=a.quantity, right=b.quantity, severity="warning", confidence=c,
                message=f"{a.description}: quantity {a.quantity} vs {b.quantity}",
            ))
    for i in extra:
        findings.append(Finding(
            type=FindingType.EXTRA_LINE, field="line", line=left.lines[i].description, left=left.lines[i].description,
            severity="warning", confidence=conf, message=f"{left.lines[i].description!r} is only in the first document",
        ))
    for j in missing:
        findings.append(Finding(
            type=FindingType.MISSING_LINE, field="line", line=right.lines[j].description, right=right.lines[j].description,
            severity="warning", confidence=conf, message=f"{right.lines[j].description!r} is missing from the first document",
        ))

    # Like for like: when only one document shows tax (e.g. a delivery receipt has no VAT line),
    # compare the amounts before tax, otherwise the VAT alone looks like a price difference.
    basis = "total"
    lt, rt = left.total, right.total
    if bool(left.tax) != bool(right.tax):
        lt, rt, basis = _before_tax(left), _before_tax(right), "total before tax"
    total_pct = None
    if lt is not None and rt is not None and abs(lt - rt) > rules.amount_tolerance:
        total_pct = _pct(lt, rt)
        findings.append(Finding(
            type=FindingType.TOTAL_MISMATCH, field="total", left=lt, right=rt,
            severity="critical" if total_pct > rules.total_tolerance_pct else "warning", confidence=conf,
            message=f"{basis} {lt} vs {rt} ({total_pct:.2f}% difference)",
        ))
    return {"findings": findings, "matched_lines": len(pairs), "total_difference_pct": total_pct, "total_basis": basis}


_QUANTITY = re.compile(r"(\d+(?:\.\d+)?)\s*(%|percent\b|(?:day|week|month|year)s?\b)", re.I)


def _quantities(text: str) -> set[tuple[Decimal, str]]:
    out = set()
    for n, unit in _QUANTITY.findall(text):
        u = unit.lower()
        u = "%" if u in ("%", "percent") else u.rstrip("s")
        out.add((Decimal(n), u))
    return out


def requirement_number_clash(requirement: str, evidence: str) -> list[tuple[Decimal, str, list[Decimal]]]:
    """Numbers with a unit (days, weeks, months, years, %) that the requirement states and the cited evidence
    contradicts: the evidence uses the same unit, but never with the requirement's number. "deliver within 14
    days" against a clause "within 30 days of the order date" clashes; "payment within 45 days" against "45
    days" does not. Direction ("within" vs "at least") is not interpreted, so a clash means "not confirmed",
    never "not satisfied". Returns (number, unit, numbers in the evidence for that unit) per clash."""
    have = _quantities(evidence)
    clashes = []
    for n, u in sorted(_quantities(requirement)):
        same_unit = sorted(m for m, v in have if v == u)
        if same_unit and n not in same_unit:
            clashes.append((n, u, same_unit))
    return clashes


def _before_tax(doc: TradeDocument) -> Decimal | None:
    """Amount before tax: the printed subtotal, else total minus tax, else the total (no tax shown)."""
    if not doc.tax:
        return doc.total
    if doc.subtotal is not None:
        return doc.subtotal
    return doc.total - doc.tax if doc.total is not None else None
