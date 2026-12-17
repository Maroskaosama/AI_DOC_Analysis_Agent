"""Typed contracts shared by the MCP server and the agent.

Every tool returns a ToolResponse: either ok=True with data, or ok=False with a
structured ToolError. The agent never has to parse free-text exceptions.
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator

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
        if v is not None:
            for d in v:
                if not re.fullmatch(ID_PATTERN, d):
                    raise ValueError(f"invalid doc_id: {d!r}")
        return v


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
