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
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from common.config import Settings, get_settings
from common.db import connect, doc_expiry, init_db
from common.schemas import (
    ALLOWED_EXTENSIONS,
    ErrorCode,
    ParseDocumentInput,
    ParsedDocument,
    SearchDocumentInput,
    ToolError,
    ToolResponse,
)
from common.telemetry import span, tool_calls
from document_processing.chunking import chunk_pages
from document_processing.parsers import ParseError, ocr_available, parse_file
from mcp_server.retrieval import search


class ToolFailure(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.error = ToolError.of(code, message)


def _active_fault(tool: str, s: Settings) -> str:
    """Fault injection: env var (FAULT_SEARCH=timeout) or data/faults.json ({"search_document": "error"}).
    The JSON file is re-read on each call so a demo can break a tool without restarting."""
    path = s.data_dir / "faults.json"
    if path.exists():
        try:
            fault = json.loads(path.read_text()).get(tool, "")
            if fault:
                return fault
        except json.JSONDecodeError:
            pass
    return os.getenv(f"FAULT_{tool.split('_')[0].upper()}", "")


def run_tool(name: str, model: type[BaseModel], raw: dict[str, Any], fn: Callable[[Any, Settings], dict]) -> ToolResponse:
    s = get_settings()
    start = time.perf_counter()
    with span(f"tool.{name}", **{"tool.name": name}) as sp:
        try:
            fault = _active_fault(name, s)
            if fault == "timeout":
                time.sleep(s.tool_timeout_s + 5)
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
        sp.set_attribute("tool.status", status)
        sp.set_attribute("tool.latency_ms", int((time.perf_counter() - start) * 1000))
        tool_calls.add(1, {"tool": name, "status": status})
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
            return ParsedDocument(
                doc_id=row["doc_id"], filename=args.filename, pages=row["pages"], chunks=n,
                ocr_pages=json.loads(row["ocr_pages"] or "[]"),
            ).model_dump()

    try:
        parsed = parse_file(path, s.max_pages)
    except ParseError as e:
        raise ToolFailure(ErrorCode.PARSE_FAILED, str(e)) from e
    pages = parsed.pages
    chunks = chunk_pages(pages)
    if not chunks:
        hint = "" if ocr_available() else " (scanned PDF and OCR is not installed)"
        raise ToolFailure(ErrorCode.PARSE_FAILED, f"no extractable text{hint}")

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
        doc_id=doc_id, filename=args.filename, pages=len(pages), chunks=len(chunks), ocr_pages=parsed.ocr_pages
    ).model_dump()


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
