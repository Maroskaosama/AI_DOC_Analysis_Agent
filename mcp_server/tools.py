"""Tool implementations as plain functions so they can be unit-tested without MCP.

Each function validates its input with Pydantic and returns a ToolResponse.
Exceptions never escape: they become structured ToolErrors.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from common import approval, guards
from common.config import Settings, get_settings
from common.db import audit, connect, doc_expiry, init_db
from common.schemas import (
    ALLOWED_EXTENSIONS,
    DOCUMENT_SCHEMAS,
    CalculateTotalsInput,
    Chunk,
    CheckRequirementsInput,
    CompareDocumentsInput,
    ErrorCode,
    ExtractFieldsInput,
    Finding,
    LineItem,
    ParseDocumentInput,
    ParsedDocument,
    RecordDecisionInput,
    RequirementResult,
    SearchDocumentInput,
    ToolError,
    ToolResponse,
    CURRENCY_SYMBOLS,
    TradeDocument,
    field_outline,
)
from common.injection import suspicious
from common.telemetry import guard_trips, injection_flags, mark_error, span, tool_calls, tool_latency
from document_processing.chunking import chunk_pages
from document_processing import sandbox, structured
from document_processing.parsers import ParseError, ocr_available, parse_file
from mcp_server import business
from mcp_server.retrieval import search


class ToolFailure(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.error = ToolError.of(code, message)


def _active_fault(tool: str, s: Settings, user_id: str = "") -> str:
    """Fault injection: env var (FAULT_SEARCH=timeout) or data/faults.json ({"search_document": "error"}).
    The JSON file is re-read on each call so a demo can break a tool without restarting.
    {"users": {"sim_u1": {"extract_fields": "timeout"}}} breaks a tool for one user only: the traffic
    simulator uses it so its faults never reach real users of the same stack."""
    path = s.data_dir / "faults.json"
    if path.exists():
        try:
            faults = json.loads(path.read_text())
            per_user = (faults.get("users") or {}).get(user_id) or {} if user_id else {}
            fault = per_user.get(tool) or faults.get(tool, "")
            if fault:
                return fault
        except (json.JSONDecodeError, AttributeError):
            pass
    return os.getenv(f"FAULT_{tool.split('_')[0].upper()}", "")


def run_tool(name: str, model: type[BaseModel], raw: dict[str, Any], fn: Callable[[Any, Settings], dict]) -> ToolResponse:
    s = get_settings()
    start = time.perf_counter()
    with span(f"tool.{name}", **{"tool.name": name}) as sp:
        try:
            fault = _active_fault(name, s, str(raw.get("user_id", "")) if isinstance(raw, dict) else "")
            if fault:
                sp.set_attribute("fault.injected", fault)
            if fault == "timeout":
                time.sleep(s.timeout_for(name) + s.fault_timeout_extra_s)
            elif fault == "error":
                raise ToolFailure(ErrorCode.INTERNAL, "injected fault")
            args = model.model_validate(raw)
            resp = ToolResponse(ok=True, tool=name, data=fn(args, s))
        except ValidationError as e:
            resp = ToolResponse(ok=False, tool=name, error=ToolError.of(ErrorCode.VALIDATION, _short(e)))
        except ToolFailure as e:
            resp = ToolResponse(ok=False, tool=name, error=e.error)
        except Exception as e:  # last resort: never leak a stack trace to the model
            resp = ToolResponse(ok=False, tool=name, error=ToolError.of(ErrorCode.INTERNAL, type(e).__name__))
        status = "ok" if resp.ok else resp.error.code.value
        elapsed = time.perf_counter() - start
        sp.set_attribute("tool.status", status)
        sp.set_attribute("tool.latency_ms", int(elapsed * 1000))
        if not resp.ok:
            mark_error(sp, f"{name}: {status}")
        tool_calls.add(1, {"tool": name, "status": status})
        tool_latency.record(elapsed, {"tool": name})
        return resp


def _short(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())[:500]


def _user_file(s: Settings, user_id: str, filename: str) -> Path:
    base = (s.upload_dir / user_id).resolve()
    path = (base / filename).resolve()
    if base not in path.parents:  # path traversal guard (also blocked by the filename regex)
        raise ToolFailure(ErrorCode.FORBIDDEN, "path outside user folder")
    return path


# ---------------- parse_document ----------------

def _parse_document(args: ParseDocumentInput, s: Settings) -> dict:
    path = _user_file(s, args.user_id, args.filename)
    if not path.exists():
        raise ToolFailure(ErrorCode.NOT_FOUND, f"{args.filename} not uploaded for this user")
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ToolFailure(ErrorCode.UNSUPPORTED, path.suffix)
    if path.stat().st_size > s.max_upload_mb * 1024 * 1024:
        raise ToolFailure(ErrorCode.TOO_LARGE, f"limit is {s.max_upload_mb} MB")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()

    init_db(s.db_path)
    with connect(s.db_path) as conn:
        row = conn.execute(
            "SELECT doc_id, pages, ocr_pages FROM documents WHERE user_id=? AND sha256=?", (args.user_id, sha)
        ).fetchone()
        if row:  # idempotent: same file already parsed for this user
            n = conn.execute("SELECT COUNT(*) FROM chunks WHERE doc_id=?", (row["doc_id"],)).fetchone()[0]
            first = conn.execute("SELECT text FROM chunks WHERE doc_id=? ORDER BY rowid LIMIT 1", (row["doc_id"],)).fetchone()
            return ParsedDocument(
                doc_id=row["doc_id"], filename=args.filename, pages=row["pages"], chunks=n,
                ocr_pages=json.loads(row["ocr_pages"] or "[]"), preview=_preview(first["text"] if first else ""),
            ).model_dump()

    try:
        if s.parse_sandbox and sandbox.available():   # Phase 4: memory/CPU/time-capped child process
            parsed = sandbox.parse_isolated(path, s.max_pages, timeout_s=s.parse_timeout_s, memory_mb=s.parse_memory_mb)
        else:
            parsed = parse_file(path, s.max_pages)
    except ParseError as e:
        raise ToolFailure(ErrorCode.PARSE_FAILED, str(e)) from e
    pages = parsed.pages
    chunks = chunk_pages(pages)
    if not chunks:
        hint = "" if ocr_available() else " (scanned PDF and OCR is not installed)"
        raise ToolFailure(ErrorCode.PARSE_FAILED, f"no extractable text{hint}")

    _flag_injection(chunks)
    doc_id = "d_" + uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()
    with connect(s.db_path) as conn:
        conn.execute(
            "INSERT INTO documents (doc_id, user_id, filename, sha256, pages, ocr_pages, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (doc_id, args.user_id, args.filename, sha, len(pages), json.dumps(parsed.ocr_pages), now, doc_expiry()),
        )
        conn.executemany(
            "INSERT INTO chunks (chunk_id, doc_id, user_id, page, text) VALUES (?,?,?,?,?)",
            [(f"{doc_id}_c{i}", doc_id, args.user_id, p, t) for i, (p, t) in enumerate(chunks)],
        )
    return ParsedDocument(
        doc_id=doc_id, filename=args.filename, pages=len(pages), chunks=len(chunks), ocr_pages=parsed.ocr_pages,
        preview=_preview(chunks[0][1]),
    ).model_dump()


def _flag_injection(chunks: list[tuple[int, str]]) -> None:
    """Monitoring only (Phase 3): count document text that reads like an instruction to the agent."""
    from opentelemetry import trace

    hits = sorted({h for _, text in chunks for h in suspicious(text)})
    if hits:
        trace.get_current_span().set_attribute("security.injection_suspected", ",".join(hits))
        for h in hits:
            injection_flags.add(1, {"source": "document", "pattern": h})


def _guard_doc(text: str) -> str:
    """Input guard (Phase 4, common/guards.py) for document text placed in a model prompt. Off: unchanged."""
    from opentelemetry import trace

    g = guards.sanitize_document(text)
    if g.violations:
        trace.get_current_span().set_attribute("security.document_sanitized", ",".join(g.violations))
        guard_trips.add(1, {"guard": "input_document"})
    return g.text


def _preview(text: str, chars: int = 200) -> str:
    return " ".join(text.split())[:chars]


def parse_document(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("parse_document", ParseDocumentInput, raw, _parse_document)


# ---------------- search_document ----------------

def _search_document(args: SearchDocumentInput, s: Settings) -> dict:
    init_db(s.db_path)
    if args.doc_ids:
        with connect(s.db_path) as conn:
            owned = {
                r["doc_id"]
                for r in conn.execute(
                    f"SELECT doc_id FROM documents WHERE user_id=? AND doc_id IN ({','.join('?' * len(args.doc_ids))})",
                    [args.user_id, *args.doc_ids],
                )
            }
        if set(args.doc_ids) - owned:
            # Same answer whether the doc belongs to someone else or does not exist.
            raise ToolFailure(ErrorCode.NOT_FOUND, "one or more doc_ids not found")
    hits = search(s.db_path, args.user_id, args.query, args.top_k, args.doc_ids)
    return {"chunks": [h.model_dump() for h in hits]}


def search_document(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("search_document", SearchDocumentInput, raw, _search_document)


# ---------------- shared helpers for the Phase 1 tools ----------------

def _owned_doc(s: Settings, user_id: str, doc_id: str) -> dict:
    """The document row if this user owns it. Same error for "someone else's" and "does not exist"."""
    init_db(s.db_path)
    with connect(s.db_path) as conn:
        row = conn.execute(
            "SELECT doc_id, filename FROM documents WHERE user_id=? AND doc_id=?", (user_id, doc_id)
        ).fetchone()
    if not row:
        raise ToolFailure(ErrorCode.NOT_FOUND, f"document {doc_id} not found; call parse_document first")
    return dict(row)


def _doc_chunks(s: Settings, user_id: str, doc_id: str) -> list[dict]:
    with connect(s.db_path) as conn:
        rows = conn.execute(
            "SELECT chunk_id, page, text FROM chunks WHERE user_id=? AND doc_id=? ORDER BY rowid", (user_id, doc_id)
        ).fetchall()
    return [dict(r) for r in rows]


def _load_extraction(s: Settings, user_id: str, doc_id: str) -> tuple[TradeDocument, dict]:
    _owned_doc(s, user_id, doc_id)
    with connect(s.db_path) as conn:
        row = conn.execute("SELECT kind, payload FROM extractions WHERE user_id=? AND doc_id=?", (user_id, doc_id)).fetchone()
    if not row:
        raise ToolFailure(ErrorCode.NOT_FOUND, f"no extracted fields for {doc_id}; call extract_fields first")
    payload = json.loads(row["payload"])
    return DOCUMENT_SCHEMAS[row["kind"]].model_validate(payload["fields"]), payload


def _rules(s: Settings, *extractions: dict) -> business.Rules:
    # A retried or partial extraction makes every downstream finding less certain.
    clean = all(e.get("valid") and e.get("attempts") == 1 for e in extractions)
    return business.Rules(
        price_tolerance=Decimal(str(s.price_tolerance)),
        amount_tolerance=Decimal(str(s.amount_tolerance)),
        total_tolerance_pct=Decimal(str(s.total_tolerance_pct)),
        base_confidence=0.95 if clean else 0.75,
    )


def _needles(value: Any) -> list[str]:
    """Ways a value may be printed: 1250, 1250.00, 1,250.00 for numbers; the text itself otherwise."""
    if value is None:
        return []
    if isinstance(value, Decimal):
        return list(dict.fromkeys([f"{value:,.2f}", f"{value:.2f}", format(value.normalize(), "f")]))
    return [str(value)]


def _evidence(chunks: list[dict], doc: dict, findings: list[Finding]) -> list[dict]:
    """The cited chunks with their text, so the agent's verifier can check each value against its source."""
    cited = {cid for f in findings for cid in f.chunk_ids}
    return [Chunk(chunk_id=c["chunk_id"], doc_id=doc["doc_id"], filename=doc["filename"], page=c["page"],
                  text=c["text"]).model_dump() for c in chunks if c["chunk_id"] in cited]


def _locate(chunks: list[dict], *values: Any, near: str | None = None) -> list[str]:
    """Evidence for a finding: the chunk showing the value, preferring one that also names the line item."""
    needles = [n.lower() for v in values for n in _needles(v)]
    hits = [c for c in chunks if any(n in c["text"].lower() for n in needles)]
    if near:
        both = [c for c in hits if near.lower() in c["text"].lower()]
        hits = both or hits or [c for c in chunks if near.lower() in c["text"].lower()]
    return [hits[0]["chunk_id"]] if hits else []


def _jsonable(v: Any) -> Any:
    """Tool data goes over MCP as JSON: Decimals become strings so no precision is lost."""
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, Finding):
        return v.model_dump(mode="json")
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v


def _llm(messages: list[dict], purpose: str):
    """Model call from inside a tool. llm.complete already retried transient failures and waited for the
    server, so the tool error is not retried again by the MCP client (that would multiply the wait).
    The message keeps the failure kind ("model call failed: connection ...") for the eval report."""
    from agent import llm

    try:
        return llm.complete(messages, purpose, json_mode=True)
    except llm.LLMError as e:
        code = ErrorCode.TIMEOUT if e.kind == "timeout" else ErrorCode.INTERNAL
        failure = ToolFailure(code, f"model call failed: {e.kind} ({e.message})"[:300])
        failure.error.retryable = False
        failure.llm_kind = e.kind
        raise failure from e
    except Exception as e:  # not wrapped (e.g. a test double): not retried yet, so the client may retry it
        kind, _ = llm.classify_error(e)
        failure = ToolFailure(ErrorCode.TIMEOUT if kind == "timeout" else ErrorCode.INTERNAL,
                              f"model call failed: {kind} ({type(e).__name__})")
        failure.llm_kind = kind
        raise failure from e


def _system() -> dict:
    from agent import prompts

    return {"role": "system", "content": prompts.load("system")}


# ---------------- extract_fields ----------------

def _partial(cls: type[TradeDocument], data: dict) -> tuple[TradeDocument, list[str], list[str]]:
    """Keep every field that validates; drop (and report) the ones that do not. Never guess."""
    data = {k: v for k, v in data.items() if k in cls.model_fields}
    lines = data.get("lines") if isinstance(data.get("lines"), list) else []
    dropped: list[str] = []
    details: list[str] = []  # human-readable: which value was dropped and why
    original = list(range(len(lines)))  # line index in the model's answer, so "lines[2]" names the printed row
    for _ in range(len(cls.model_fields) + len(lines) + 1):
        try:
            return cls.model_validate({**data, "lines": lines}), dropped, details
        except ValidationError as e:
            err = e.errors()[0]
            loc = err["loc"]
            if loc[0] == "lines" and len(loc) > 1 and isinstance(loc[1], int):
                i = loc[1]
                row = lines[i] if isinstance(lines[i], dict) else {}
                name = str(row.get("description") or f"row {original[i] + 1}")[:60]
                field = f" {loc[2]}" if len(loc) > 2 else ""
                dropped.append(f"lines[{original[i]}]")
                details.append(f"line {original[i] + 1} ({name}){field}: {err['msg']}")
                lines = [ln for k, ln in enumerate(lines) if k != i]
                original = [o for k, o in enumerate(original) if k != i]
            else:
                dropped.append(str(loc[0]))
                details.append(f"{loc[0]}: {err['msg']}")
                data.pop(loc[0], None)
                if loc[0] == "lines":
                    lines = []
    return cls(), dropped + ["(all)"], details + ["nothing could be validated"]


def _extract_fields(args: ExtractFieldsInput, s: Settings) -> dict:
    from agent import prompts
    from agent.llm import parse_json

    doc = _owned_doc(s, args.user_id, args.doc_id)
    chunks = _doc_chunks(s, args.user_id, args.doc_id)
    text = _dedupe_text(chunks)[: s.extract_max_chars]
    cls = DOCUMENT_SCHEMAS[args.kind]
    # Input guard: the model sees the document without instruction-like lines; grounding below uses `text`.
    messages = [_system(), {"role": "user", "content": prompts.render(
        "extract", kind=args.kind.replace("_", " "), fields=field_outline(cls), document=_guard_doc(text))}]

    tokens, attempts, data, model = 0, 0, {}, None
    source, model_error = "model", None
    for attempts in (1, 2):  # one retry, with the validation errors, then a partial result
        try:
            r = _llm(messages, "extract")
        except ToolFailure as e:
            # Infrastructure failures stay failures. A model that cannot produce output (stuck repeating
            # tokens, unusable answer) falls back to the labelled text, when the document has any.
            kind = getattr(e, "llm_kind", None)
            fallback = structured.rule_extract(text, list(cls.model_fields))
            if kind in _INFRA_KINDS or kind is None or not _has_content(fallback):
                raise
            source, model_error, data = "rules", {"kind": kind, "message": e.error.message[:200]}, fallback
            model = None
            break
        tokens += r.input_tokens + r.output_tokens
        try:
            data = parse_json(r.text)
            model = cls.model_validate(data)
            break
        except (ValueError, ValidationError) as e:
            errors = _short(e) if isinstance(e, ValidationError) else str(e)
            messages += [{"role": "assistant", "content": r.text[:2000]},
                         {"role": "user", "content": f"That JSON is invalid: {errors}\nReturn the corrected JSON only."}]
    invalid: list[str] = []
    invalid_details: list[str] = []
    if model is None:
        model, invalid, invalid_details = _partial(cls, data if isinstance(data, dict) else {})
    corrections = [f"the model could not produce an extraction ({model_error['kind']}); fields were read "
                   f"deterministically from the document's labelled text"] if model_error else []
    grounded, dropped, drop_details = _ground_in_text(model, text)
    corrections += grounded
    invalid, invalid_details = invalid + dropped, invalid_details + drop_details
    corrections += _fix_discount_signs(model)
    fields = model.model_dump(mode="json")
    result = {"valid": not invalid, "attempts": attempts, "fields": fields, "source": source}
    with connect(s.db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO extractions (doc_id, user_id, kind, payload, created_at) VALUES (?,?,?,?,?)",
            (args.doc_id, args.user_id, args.kind, json.dumps(result), datetime.now(timezone.utc).isoformat()),
        )
    return {"doc_id": args.doc_id, "filename": doc["filename"], "kind": args.kind, "fields": fields,
            "missing": model.missing_fields(), "invalid": invalid, "invalid_details": invalid_details,
            "corrections": corrections, "valid": not invalid, "source": source, "model_error": model_error,
            "attempts": attempts, "llm_tokens": tokens}


_INFRA_KINDS = {"timeout", "connection", "server_error", "rate_limit", "model_missing"}   # agent.llm.LLMError.INFRA_KINDS
_CENT = Decimal("0.005")


def _has_content(fields: dict) -> bool:
    return bool(fields.get("lines")) or any(fields.get(k) for k in structured.AMOUNT_FIELDS)


def _same_lines(a: list, b: list) -> bool:
    def close(x, y):
        return (x is None and y is None) or (x is not None and y is not None and abs(x - y) <= _CENT)
    return len(a) == len(b) and all(close(x.quantity, y.quantity) and close(x.unit_price, y.unit_price)
                                    and close(x.line_total, y.line_total) for x, y in zip(a, b))


def _ground_in_text(doc: TradeDocument, text: str) -> tuple[list[str], list[str], list[str]]:
    """Numbers must come from the document (no citation, no claim). Generic, not per case:
    - line items: when the parser printed labelled table rows and every row validates, those rows are the
      line items; a model answer that differs (a dropped or merged row, a misread amount) is replaced
    - subtotal / discount / tax / total: a value printed as "Label: value" wins over the model's; a value
      that appears nowhere in the document is dropped and reported, never kept as a guess
    Returns (corrections, dropped fields, details). Every change is reported to the user."""
    notes: list[str] = []
    dropped: list[str] = []
    details: list[str] = []
    rows = structured.table_rows(text)
    if rows:
        try:
            items = [LineItem.model_validate(r) for r in rows]
        except ValidationError:
            items = []
        if items and not _same_lines(doc.lines, items):
            notes.append(f"line items read from the document's {len(items)} table row(s); the model's "
                         f"{len(doc.lines)} extracted line(s) did not match them")
            doc.lines = items
    printed = structured.labelled_amounts(text)
    in_text = structured.numbers_in(text)
    for field in structured.AMOUNT_FIELDS:
        if field not in type(doc).model_fields:
            continue
        cur = getattr(doc, field)
        want = structured.to_decimal(printed.get(field))
        if want is not None:
            want = abs(want) if field in ("discount", "tax") else want
            if cur is None or abs(cur - want) > _CENT:
                notes.append(f"{field}: {want} as printed in the document"
                             + (f" (the model read {cur})" if cur is not None else " (the model left it out)"))
                setattr(doc, field, want)
        elif cur is not None and abs(cur) not in in_text:
            dropped.append(field)
            details.append(f"{field}: {cur} does not appear in the document; left out, not guessed")
            setattr(doc, field, None)
    notes += _ground_text_fields(doc, text)
    return notes, dropped, details


def _ground_text_fields(doc: TradeDocument, text: str) -> list[str]:
    """Identifiers and currency must come from the document too (RCA 0006 R3, RCA 0007 Q1). A value printed as
    "Label: value" or in the title line ("INVOICE INV-2376") wins over the model's, and fills one the model left
    out; a model value printed nowhere is left out and so reported as missing. Never invalid: the field is
    reported, not guessed, and the extraction keeps its confidence. Every change is reported to the user."""
    notes: list[str] = []
    printed = structured.labelled_text_fields(text)
    for field in structured.TEXT_FIELDS:
        if field not in type(doc).model_fields:
            continue
        cur = getattr(doc, field)
        want = printed.get(field)
        if field == "currency" and want is not None:
            want = CURRENCY_SYMBOLS.get(want, want.upper())
            if not (len(want) == 3 and want.isalpha()):
                continue   # printed as a name ("Egyptian pound"): the model's code for it is kept
        if want is not None:
            if cur is None or cur.strip().lower() != want.lower():
                notes.append(f"{field}: {want} as printed in the document"
                             + (f" (the model read {cur})" if cur is not None else " (the model left it out)"))
                setattr(doc, field, want)
        elif cur is not None:
            symbols = [s for s, code in CURRENCY_SYMBOLS.items() if code == cur] if field == "currency" else []
            if not any(structured.appears_in(v, text) for v in [cur, *symbols]):
                notes.append(f"{field}: {cur} does not appear in the document; left out, not guessed")
                setattr(doc, field, None)
    return notes


def _fix_discount_signs(doc: TradeDocument) -> list[str]:
    """A discount row printed as -100.00 is sometimes extracted as unit_price -100 but line_total 100 (seen live
    with qwen2.5:3b). When the two have the same size and opposite signs, it is one discount: make both negative.
    Every correction is reported; amounts are never changed otherwise."""
    notes = []
    for i, ln in enumerate(doc.lines):
        if ln.unit_price is None or ln.line_total is None or (ln.unit_price < 0) == (ln.line_total < 0):
            continue
        if ln.unit_price == 0 or ln.line_total == 0:
            continue
        if abs(abs(ln.quantity * ln.unit_price) - abs(ln.line_total)) <= Decimal("0.01"):
            ln.unit_price, ln.line_total = -abs(ln.unit_price), -abs(ln.line_total)
            notes.append(f"line {i + 1} ({ln.description[:60]}): discount row, sign made consistent ({ln.line_total})")
    return notes


def _dedupe_text(chunks: list[dict]) -> str:
    """Rebuild page text from chunks. Consecutive chunks on a page repeat the previous chunk's last
    lines (the overlap); drop exactly that repeated prefix, so genuinely identical rows survive."""
    out: list[str] = []
    page, prev = None, []
    for c in chunks:
        lines = c["text"].splitlines()
        if c["page"] != page:
            out.append(f"--- page {c['page']} ---")
            page, prev = c["page"], []
        k = next((n for n in range(min(len(prev), len(lines)), 0, -1) if prev[-n:] == lines[:n]), 0)
        out.extend(lines[k:])
        prev = lines
    return "\n".join(out)


def extract_fields(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("extract_fields", ExtractFieldsInput, raw, _extract_fields)


# ---------------- calculate_totals ----------------

def _calculate_totals(args: CalculateTotalsInput, s: Settings) -> dict:
    doc, meta = _load_extraction(s, args.user_id, args.doc_id)
    out = business.calculate_totals(doc, _rules(s, meta))
    chunks = _doc_chunks(s, args.user_id, args.doc_id)
    for f in out["findings"]:
        f.doc_ids = [args.doc_id]
        f.chunk_ids = _locate(chunks, f.left, near=f.line)
    evidence = _evidence(chunks, _owned_doc(s, args.user_id, args.doc_id), out["findings"])
    return _jsonable({"doc_id": args.doc_id, **out, "evidence": evidence})


def calculate_totals(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("calculate_totals", CalculateTotalsInput, raw, _calculate_totals)


# ---------------- compare_documents ----------------

def _compare_documents(args: CompareDocumentsInput, s: Settings) -> dict:
    left, lmeta = _load_extraction(s, args.user_id, args.left_doc_id)
    right, rmeta = _load_extraction(s, args.user_id, args.right_doc_id)
    out = business.compare(left, right, _rules(s, lmeta, rmeta))
    lchunks = _doc_chunks(s, args.user_id, args.left_doc_id)
    rchunks = _doc_chunks(s, args.user_id, args.right_doc_id)
    for f in out["findings"]:
        f.doc_ids = [args.left_doc_id, args.right_doc_id]
        f.chunk_ids = _locate(lchunks, f.left, near=f.line) + _locate(rchunks, f.right, near=f.line)
    evidence = (_evidence(lchunks, _owned_doc(s, args.user_id, args.left_doc_id), out["findings"])
                + _evidence(rchunks, _owned_doc(s, args.user_id, args.right_doc_id), out["findings"]))
    return _jsonable({"left_doc_id": args.left_doc_id, "right_doc_id": args.right_doc_id, **out, "evidence": evidence})


def compare_documents(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("compare_documents", CompareDocumentsInput, raw, _compare_documents)


# ---------------- check_requirements ----------------

def _check_requirements(args: CheckRequirementsInput, s: Settings) -> dict:
    from agent import prompts
    from agent.llm import parse_json

    if len(args.requirements) > s.max_requirements:
        raise ToolFailure(ErrorCode.VALIDATION, f"at most {s.max_requirements} requirements per call")
    for d in args.doc_ids or []:
        _owned_doc(s, args.user_id, d)
    results, evidence, tokens = [], {}, 0
    for req in args.requirements:
        hits = search(s.db_path, args.user_id, req.text, 3, args.doc_ids)
        if not hits:
            results.append(RequirementResult(requirement=req.text, critical=req.critical, status="unclear",
                                             confidence=0.0, reason="no relevant text found in the documents"))
            continue
        ids = {f"E{i + 1}": h for i, h in enumerate(hits)}
        block = "\n\n".join(f"[{eid}] ({h.cite()})\n<<<\n{_guard_doc(h.text)}\n>>>" for eid, h in ids.items())
        r = _llm([_system(), {"role": "user", "content": prompts.render(
            "check_requirement", requirement=req.text, evidence=block)}], "check_requirement")
        tokens += r.input_tokens + r.output_tokens
        try:
            out = parse_json(r.text)
            cited = [ids[e].chunk_id for e in out.get("evidence", []) if e in ids]  # drop invented ids
            res = RequirementResult(requirement=req.text, critical=req.critical, status=out.get("status", "unclear"),
                                    confidence=float(out.get("confidence", 0.0)), chunk_ids=cited,
                                    reason=str(out.get("reason", ""))[:400])
        except (ValueError, TypeError, ValidationError):
            res = RequirementResult(requirement=req.text, critical=req.critical, status="unclear",
                                    confidence=0.0, reason="model answer was not valid")
        res = _confirm_numbers(res, req.text, hits)
        results.append(res)
        for h in hits:
            if h.chunk_id in res.chunk_ids:
                evidence[h.chunk_id] = h.model_dump()
    return {"results": [r.model_dump(mode="json") for r in results], "evidence": list(evidence.values()),
            "llm_tokens": tokens}


def _confirm_numbers(res: RequirementResult, requirement: str, hits: list) -> RequirementResult:
    """A "satisfied" verdict must not contradict the numbers in the text it cites (RCA 0007, DOC_023: "within 14
    days" judged satisfied by a "30 days" clause). On a clash the verdict becomes "unclear" with the numbers in the
    reason, so a critical requirement escalates to a person; it is never turned into "not satisfied", because
    the direction of the requirement is not interpreted in code. Correctness check, so GUARDS=off keeps it."""
    if res.status != "satisfied":
        return res
    cited = [h.text for h in hits if h.chunk_id in res.chunk_ids] or [h.text for h in hits]
    clashes = business.requirement_number_clash(requirement, "\n".join(cited))
    if not clashes:
        return res
    said = "; ".join(f"the requirement says {n:g} {u}, the cited text says "
                     + ", ".join(f"{m:g} {u}" for m in seen) for n, u, seen in clashes)
    return res.model_copy(update={"status": "unclear", "confidence": min(res.confidence, 0.5),
                                  "reason": f"not confirmed: {said} (the model had answered satisfied)"[:400]})


def check_requirements(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("check_requirements", CheckRequirementsInput, raw, _check_requirements)


# ---------------- record_decision (irreversible, human-gated) ----------------

def _record_decision(args: RecordDecisionInput, s: Settings) -> dict:
    try:
        approval.verify(args.approval_token, user_id=args.user_id, session_id=args.session_id,
                        decision=args.decision, subject=args.subject)
    except approval.ApprovalError as e:
        raise ToolFailure(ErrorCode.FORBIDDEN, str(e)) from e
    init_db(s.db_path)
    sha = approval.token_sha(args.approval_token)
    now = datetime.now(timezone.utc).isoformat()
    with connect(s.db_path) as conn:
        claimed = conn.execute(
            "INSERT OR IGNORE INTO used_approvals (token_sha, user_id, used_at) VALUES (?,?,?)", (sha, args.user_id, now)
        ).rowcount
    if not claimed:
        raise ToolFailure(ErrorCode.FORBIDDEN, "approval token already used")
    audit_id = audit(s.db_path, user_id=args.user_id, session_id=args.session_id, actor=f"human:{args.approver}",
                     action=f"decision.{args.decision}",
                     detail={"subject": args.subject, "note": args.note, "token_sha": sha[:16]})
    return {"audit_id": audit_id, "decision": args.decision, "subject": args.subject, "recorded_at": now}


def record_decision(raw: dict[str, Any]) -> ToolResponse:
    return run_tool("record_decision", RecordDecisionInput, raw, _record_decision)
