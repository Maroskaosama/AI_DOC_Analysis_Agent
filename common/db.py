"""SQLite persistence. Every table carries user_id and every query filters on it."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id      TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    filename    TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    pages       INTEGER NOT NULL,
    ocr_pages   TEXT NOT NULL DEFAULT '[]',   -- JSON list of page numbers read by OCR
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    UNIQUE (user_id, sha256)
);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id    TEXT PRIMARY KEY,
    doc_id      TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    page        INTEGER NOT NULL,
    text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_user ON chunks(user_id);
CREATE TABLE IF NOT EXISTS findings (
    finding_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    payload     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS corrections (
    correction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    payload     TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);
-- Latest validated extract_fields result per document. Later tools read values from here by
-- doc_id, so the model never passes (or alters) numbers between tools. Expires with its document.
CREATE TABLE IF NOT EXISTS extractions (
    doc_id      TEXT PRIMARY KEY REFERENCES documents(doc_id) ON DELETE CASCADE,
    user_id     TEXT NOT NULL,
    kind        TEXT NOT NULL,
    payload     TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
-- Approval tokens are single use: a replayed token is refused.
CREATE TABLE IF NOT EXISTS used_approvals (
    token_sha   TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    used_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    actor       TEXT NOT NULL,      -- 'agent' or 'human:<id>'
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL
);
"""

DOC_TTL_DAYS = 7
CORRECTION_TTL_DAYS = 90


def _now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)")}
        if "ocr_pages" not in cols:  # databases created before OCR support
            conn.execute("ALTER TABLE documents ADD COLUMN ocr_pages TEXT NOT NULL DEFAULT '[]'")


def purge_expired(db_path: Path) -> int:
    """Expiry policy: documents (and their chunks) and multi-agent shared state after 7 days, corrections and feedback after 90."""
    now = _now().isoformat()
    with connect(db_path) as conn:
        n = conn.execute("DELETE FROM documents WHERE expires_at < ?", (now,)).rowcount
        n += conn.execute("DELETE FROM corrections WHERE expires_at < ?", (now,)).rowcount
        # Multi-agent shared state (C8 ablation) holds document text: it expires with the documents.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_state'").fetchone():
            cutoff = (_now() - timedelta(days=DOC_TTL_DAYS)).isoformat()
            n += conn.execute("DELETE FROM agent_state WHERE created_at < ?", (cutoff,)).rowcount
        # User feedback (Phase 4, common/feedback.py) expires after 90 days, like corrections.
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feedback'").fetchone():
            n += conn.execute("DELETE FROM feedback WHERE expires_at < ?", (now,)).rowcount
    return n


def doc_expiry() -> str:
    return (_now() + timedelta(days=DOC_TTL_DAYS)).isoformat()


def audit(db_path: Path, *, user_id: str, session_id: str, actor: str, action: str, detail: dict) -> int:
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO audit_log (ts, user_id, session_id, actor, action, detail) VALUES (?,?,?,?,?,?)",
            (_now().isoformat(), user_id, session_id, actor, action, json.dumps(detail, default=str)),
        )
        return int(cur.lastrowid)
