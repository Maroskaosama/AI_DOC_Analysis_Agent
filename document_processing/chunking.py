"""Split page text into overlapping chunks that never cross a page boundary,
so every chunk can be cited with a single page number.

Chunks are built from whole lines, so a table row ("Date: ... | Course Name: ...") is never cut
in half. Only a single line longer than max_words is split by words.
"""
from __future__ import annotations


def chunk_pages(pages: list[tuple[int, str]], max_words: int = 120, overlap: int = 30) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for page_no, text in pages:
        lines = _split_long([ln.split() for ln in text.splitlines() if ln.split()], max_words)
        cur: list[list[str]] = []
        n = 0
        for ln in lines:
            if cur and n + len(ln) > max_words:
                out.append((page_no, _join(cur)))
                cur, n = _tail(cur, overlap)
            cur.append(ln)
            n += len(ln)
        if cur:
            out.append((page_no, _join(cur)))
    return out


def _split_long(lines: list[list[str]], max_words: int) -> list[list[str]]:
    out = []
    for ln in lines:
        out.extend(ln[i : i + max_words] for i in range(0, len(ln), max_words))
    return out


def _tail(lines: list[list[str]], overlap: int) -> tuple[list[list[str]], int]:
    """The last whole lines totalling at most `overlap` words, carried into the next chunk."""
    keep: list[list[str]] = []
    n = 0
    for ln in reversed(lines):
        if n + len(ln) > overlap:
            break
        keep.insert(0, ln)
        n += len(ln)
    return keep, n


def _join(lines: list[list[str]]) -> str:
    return "\n".join(" ".join(ln) for ln in lines)
