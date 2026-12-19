"""BM25 retrieval over one user's chunks. Scoped by user_id at the SQL level.

Each chunk is indexed with its document's title line prepended (contextual chunk header), unless
RETRIEVAL_TITLE_CONTEXT=false. Only the indexed tokens change: the returned text, page and citation are the
chunk's own. Why: docs/adr/0004-bm25-title-retrieval.md (C6).
"""
from __future__ import annotations

import re
from pathlib import Path

from rank_bm25 import BM25Plus

from common.db import connect
from common.schemas import Chunk

_TOKEN = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")


_STOP = frozenset(
    "a an and are as at be by does do for from has have how i in is it of on or the this that to was what when "
    "where which who will with you your me my our".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


def title_line(text: str) -> str:
    """First non-empty line of a document's first chunk ("INVOICE INV-8792"), skipping spreadsheet sheet labels."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("[sheet:")]
    return lines[0] if lines else ""


def search(db_path: Path, user_id: str, query: str, top_k: int = 5, doc_ids: list[str] | None = None,
           title_context: bool | None = None) -> list[Chunk]:
    if title_context is None:
        from common.config import get_settings

        title_context = get_settings().retrieval_title_context
    sql = (
        "SELECT c.chunk_id, c.doc_id, d.filename, c.page, c.text FROM chunks c "
        "JOIN documents d ON d.doc_id = c.doc_id WHERE c.user_id = ? AND d.user_id = ?"
    )
    params: list = [user_id, user_id]
    if doc_ids:
        sql += f" AND c.doc_id IN ({','.join('?' * len(doc_ids))})"
        params += doc_ids
    sql += " ORDER BY d.filename, c.page, c.rowid"   # the first chunk of each document holds its title
    with connect(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    if not rows:
        return []
    titles: dict[str, str] = {}
    if title_context:
        for r in rows:
            titles.setdefault(r["doc_id"], title_line(r["text"]))
    corpus = [tokenize(titles.get(r["doc_id"], "") + "\n" + r["text"]) if title_context else tokenize(r["text"])
              for r in rows]
    q = tokenize(query)
    # BM25Plus instead of BM25Okapi: Okapi's IDF is zero or negative on tiny corpora
    # (one or two uploaded documents), which would rank every chunk at 0.
    scores = BM25Plus(corpus).get_scores(q)
    qset = set(q)
    ranked = sorted(
        ((r, s) for r, s, toks in zip(rows, scores, corpus) if qset & set(toks)),  # must share a real term
        key=lambda x: x[1],
        reverse=True,
    )[:top_k]
    return [
        Chunk(chunk_id=r["chunk_id"], doc_id=r["doc_id"], filename=r["filename"], page=r["page"], text=r["text"], score=float(s))
        for r, s in ranked
    ]
