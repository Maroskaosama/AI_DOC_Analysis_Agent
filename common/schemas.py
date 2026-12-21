"""Typed contracts shared by the MCP server and the agent.

Every tool returns a ToolResponse: either ok=True with data, or ok=False with a
structured ToolError. The agent never has to parse free-text exceptions.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, field_validator, model_validator

ID_PATTERN = r"^[A-Za-z0-9_\-]{1,64}$"
FILENAME_PATTERN = r"^[A-Za-z0-9_\-. ]{1,128}\.(pdf|docx|xlsx)$"
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx"}


class ErrorCode(str, Enum):
    VALIDATION = "validation_error"
    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"
    UNSUPPORTED = "unsupported_file"
    TOO_LARGE = "file_too_large"
    PARSE_FAILED = "parse_failed"
    TIMEOUT = "timeout"
    INTERNAL = "internal_error"


RETRYABLE = {ErrorCode.TIMEOUT, ErrorCode.INTERNAL}


class ToolError(BaseModel):
    code: ErrorCode
    message: str
    retryable: bool = False

    @classmethod
    def of(cls, code: ErrorCode, message: str) -> "ToolError":
        return cls(code=code, message=message, retryable=code in RETRYABLE)


class ToolResponse(BaseModel):
    ok: bool
    tool: str
    data: dict[str, Any] | None = None
    error: ToolError | None = None
    attempts: int = 1


# ---------- tool inputs ----------

class ParseDocumentInput(BaseModel):
    user_id: str = Field(pattern=ID_PATTERN)
    filename: str = Field(pattern=FILENAME_PATTERN)


class SearchDocumentInput(BaseModel):
    user_id: str = Field(pattern=ID_PATTERN)
    query: str = Field(min_length=1, max_length=500)
    doc_ids: list[str] | None = Field(default=None, max_length=10)
    top_k: int = Field(default=5, ge=1, le=20)

    @field_validator("doc_ids")
    @classmethod
    def _check_ids(cls, v: list[str] | None) -> list[str] | None:
        return _valid_doc_ids(v)


def _valid_doc_ids(v: list[str] | None) -> list[str] | None:
    if v is not None:
        for d in v:
            if not re.fullmatch(ID_PATTERN, d):
                raise ValueError(f"invalid doc_id: {d!r}")
    return v


class _UserDoc(BaseModel):
    user_id: str = Field(pattern=ID_PATTERN)
    doc_id: str = Field(pattern=ID_PATTERN)


class ExtractFieldsInput(_UserDoc):
    kind: Literal["invoice", "purchase_order", "delivery_receipt"]


class CalculateTotalsInput(_UserDoc):
    pass


class CompareDocumentsInput(BaseModel):
    user_id: str = Field(pattern=ID_PATTERN)
    left_doc_id: str = Field(pattern=ID_PATTERN)    # e.g. the invoice
    right_doc_id: str = Field(pattern=ID_PATTERN)   # e.g. the purchase order

    @model_validator(mode="after")
    def _distinct(self) -> "CompareDocumentsInput":
        if self.left_doc_id == self.right_doc_id:
            raise ValueError("left_doc_id and right_doc_id must differ")
        return self


class Requirement(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    critical: bool = False


class CheckRequirementsInput(BaseModel):
    user_id: str = Field(pattern=ID_PATTERN)
    requirements: list[Requirement] = Field(min_length=1, max_length=20)
    doc_ids: list[str] | None = Field(default=None, max_length=10)

    @field_validator("doc_ids")
    @classmethod
    def _check_ids(cls, v: list[str] | None) -> list[str] | None:
        return _valid_doc_ids(v)


class RecordDecisionInput(BaseModel):
    """Irreversible action. Needs a token the UI issues when a human clicks Approve/Reject;
    the agent cannot create one, so a prompt cannot make it record a decision."""

    user_id: str = Field(pattern=ID_PATTERN)
    session_id: str = Field(pattern=ID_PATTERN)
    decision: Literal["approve", "reject"]
    subject: str = Field(min_length=1, max_length=200)   # what is decided, e.g. "INV-1001 vs PO-77"
    approver: str = Field(pattern=ID_PATTERN)
    note: str = Field(default="", max_length=500)
    approval_token: str = Field(min_length=1, max_length=512)


LLM_TOOLS = frozenset({"extract_fields", "check_requirements"})  # get the longer timeout


# ---------- tool outputs ----------

class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    filename: str
    page: int
    text: str
    score: float = 0.0

    def cite(self) -> str:
        return f"{self.filename} p.{self.page}"


class ParsedDocument(BaseModel):
    doc_id: str
    filename: str
    pages: int
    chunks: int
    ocr_pages: list[int] = Field(default_factory=list)
    preview: str = ""  # first lines of the document, so the planner can tell an invoice from a PO


# ---------- lenient parsing of LLM output ----------
# Small models return "1,250.00 EGP" or "15 January 2027" where we need a number or a date.
# These validators normalize the common forms; anything else still fails validation,
# so extract_fields can retry with the error message.

_MONEY_JUNK = re.compile(r"[^\d.\-]")
_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%d-%b-%Y", "%d/%m/%Y", "%d.%m.%Y", "%B %d, %Y", "%b %d, %Y")


def _parse_money(v: Any) -> Any:
    """'1,250.00 EGP' -> Decimal('1250.00'). Commas are thousands separators (no '1.250,00' form)."""
    if isinstance(v, str):
        cleaned = _MONEY_JUNK.sub("", v.replace(",", ""))
        if not cleaned or cleaned in {"-", "."}:
            raise ValueError(f"not a number: {v!r}")
        try:
            return Decimal(cleaned)
        except InvalidOperation as e:
            raise ValueError(f"not a number: {v!r}") from e
    if isinstance(v, float):
        return Decimal(str(v))  # avoid binary float artefacts like 12.499999
    return v


def _parse_date(v: Any) -> Any:
    """Accept ISO and common written forms; numeric dates are read day-first (15/01/2027)."""
    if isinstance(v, str):
        s = " ".join(v.replace("Sept", "Sep").split())
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        raise ValueError(f"unrecognized date: {v!r}")
    return v


CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "E£": "EGP", "LE": "EGP", "L.E.": "EGP"}


def _parse_currency(v: Any) -> Any:
    if isinstance(v, str):
        s = v.strip()
        return CURRENCY_SYMBOLS.get(s, s.upper())
    return v


Money = Annotated[Decimal, BeforeValidator(_parse_money)]
Day = Annotated[date, BeforeValidator(_parse_date)]
# Models often write a discount as -100; the amount is what matters, so it is stored as 100.
Discount = Annotated[Decimal, BeforeValidator(_parse_money), AfterValidator(abs)]
Currency = Annotated[str, BeforeValidator(_parse_currency), Field(pattern=r"^[A-Z]{3}$")]


# ---------- business documents (extract_fields output, compare_documents input) ----------
# Fields are optional because a document may genuinely lack them and extraction must never
# guess: a missing value stays None and is reported by missing_fields(). Validation still
# rejects wrong types and impossible values (negative quantity, bad currency code).
# Prices and line totals may be negative: discount and credit rows are printed as line items (-100.00).

class LineItem(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    sku: str | None = Field(default=None, max_length=64)
    quantity: Money = Field(gt=0)
    unit_price: Money | None = None   # None: not printed (e.g. delivery receipts); negative for a discount row
    line_total: Money | None = None


class TradeDocument(BaseModel):
    """Fields shared by invoices, purchase orders and delivery receipts."""

    doc_type: ClassVar[str]
    core_fields: ClassVar[tuple[str, ...]]   # needed for the comparison workflow

    supplier: str | None = Field(default=None, max_length=200)
    buyer: str | None = Field(default=None, max_length=200)
    currency: Currency | None = None
    lines: list[LineItem] = Field(default_factory=list, max_length=500)
    subtotal: Money | None = None
    discount: Discount | None = None   # an overall discount printed below the lines, as a positive amount
    tax: Money | None = Field(default=None, ge=0)
    total: Money | None = None

    def missing_fields(self) -> list[str]:
        """Core fields the extraction could not find; reported to the user, never guessed."""
        return [f for f in self.core_fields if getattr(self, f) in (None, [], "")]


class InvoiceSchema(TradeDocument):
    doc_type: ClassVar[str] = "invoice"
    core_fields: ClassVar[tuple[str, ...]] = ("invoice_number", "supplier", "currency", "lines", "total")

    invoice_number: str | None = Field(default=None, max_length=64)
    po_number: str | None = Field(default=None, max_length=64)   # links the invoice to its PO
    invoice_date: Day | None = None
    due_date: Day | None = None


class POSchema(TradeDocument):
    doc_type: ClassVar[str] = "purchase_order"
    core_fields: ClassVar[tuple[str, ...]] = ("po_number", "supplier", "currency", "lines", "total")

    po_number: str | None = Field(default=None, max_length=64)
    order_date: Day | None = None
    delivery_date: Day | None = None


class ReceiptSchema(TradeDocument):
    """Delivery receipt (goods received note): quantities matter, prices often absent."""

    doc_type: ClassVar[str] = "delivery_receipt"
    core_fields: ClassVar[tuple[str, ...]] = ("receipt_number", "supplier", "lines")

    receipt_number: str | None = Field(default=None, max_length=64)
    po_number: str | None = Field(default=None, max_length=64)
    received_date: Day | None = None


DocumentKind = Literal["invoice", "purchase_order", "delivery_receipt"]
DOCUMENT_SCHEMAS: dict[str, type[TradeDocument]] = {
    s.doc_type: s for s in (InvoiceSchema, POSchema, ReceiptSchema)
}


def field_outline(cls: type[TradeDocument]) -> str:
    """Compact field list for the extraction prompt (a 3B model copes better than with JSON Schema)."""
    def kind(name: str) -> str:
        ann = str(cls.model_fields[name].annotation)
        if name == "lines":
            return ('list of {"description": text, "sku": text or null, "quantity": number, '
                    '"unit_price": number or null, "line_total": number or null}')
        if "Decimal" in ann:
            return "number or null"
        if "date" in ann:
            return "date YYYY-MM-DD or null"
        if name == "currency":
            return "3-letter code like EGP, USD, or null"
        return "text or null"

    # The document's own identifiers and dates first: a small model listed after the long "lines"
    # description tended to skip them (PO number missed in a live qwen2.5:3b test).
    own = [n for n in cls.model_fields if n not in TradeDocument.model_fields]
    shared = [n for n in cls.model_fields if n in TradeDocument.model_fields]
    return "\n".join(f"- {name}: {kind(name)}" for name in own + shared)


# ---------- results: findings, requirement checks, escalation ----------

AutonomyMode = Literal["manual", "assist", "agent"]


class FindingType(str, Enum):
    UNIT_PRICE_MISMATCH = "unit_price_mismatch"
    QUANTITY_MISMATCH = "quantity_mismatch"
    TOTAL_MISMATCH = "total_mismatch"
    SUPPLIER_MISMATCH = "supplier_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"
    DATE_MISMATCH = "date_mismatch"
    PO_REFERENCE_MISMATCH = "po_reference_mismatch"
    MISSING_LINE = "missing_line"        # on the PO, not on the invoice
    EXTRA_LINE = "extra_line"            # on the invoice, not on the PO
    ARITHMETIC_ERROR = "arithmetic_error"  # lines + tax do not add up to the printed total
    MISSING_FIELD = "missing_field"


Value = Decimal | str | None


class Finding(BaseModel):
    """One discrepancy, with the values from each side and the chunks that show them."""

    type: FindingType
    field: str | None = Field(default=None, max_length=64)   # e.g. "unit_price", "total"
    line: str | None = Field(default=None, max_length=300)   # line item description, if line-level
    left: Value = None    # value in the first document (e.g. invoice)
    right: Value = None   # value in the second document (e.g. PO); None for single-document findings
    doc_ids: list[str] = Field(default_factory=list, max_length=4)
    severity: Literal["info", "warning", "critical"] = "warning"
    confidence: float = Field(ge=0.0, le=1.0)
    chunk_ids: list[str] = Field(default_factory=list)   # evidence; the verifier drops findings without it
    message: str = Field(default="", max_length=500)

    @property
    def is_cited(self) -> bool:
        return bool(self.chunk_ids)


RequirementStatus = Literal["satisfied", "not_satisfied", "unclear"]


class RequirementResult(BaseModel):
    requirement: str = Field(min_length=1, max_length=500)
    critical: bool = False
    status: RequirementStatus
    confidence: float = Field(ge=0.0, le=1.0)
    chunk_ids: list[str] = Field(default_factory=list)
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _no_evidence_means_unclear(self) -> "RequirementResult":
        # No citation, no claim: a verdict without evidence is downgraded, not trusted.
        if self.status != "unclear" and not self.chunk_ids:
            self.reason = f"no evidence cited; was {self.status}. {self.reason}".strip()
            self.status = "unclear"
        return self


class EscalationReason(str, Enum):
    LOW_CONFIDENCE = "low_confidence"            # any finding below the confidence threshold
    TOTAL_DIFFERENCE = "total_difference"        # totals differ by more than the tolerance
    SUPPLIER_MISMATCH = "supplier_mismatch"
    CRITICAL_UNCLEAR = "critical_requirement_unclear"
    GUARD_STOP = "guard_stop"                    # step limit, budget or loop guard fired
    APPROVAL_REQUESTED = "approval_requested"    # user asked to approve or record a decision
    TOOL_FAILURE = "tool_failure"                # a required tool failed after its retries
    UNVERIFIED = "unverified"                    # a finding's values are not in its cited text


class Escalation(BaseModel):
    """Hand-off to a human: everything they need to decide without re-reading the documents."""

    reasons: list[EscalationReason] = Field(min_length=1)
    summary: str = Field(min_length=1, max_length=1000)
    findings: list[Finding] = Field(default_factory=list)
    requirements: list[RequirementResult] = Field(default_factory=list)
    evidence: list[Chunk] = Field(default_factory=list)
