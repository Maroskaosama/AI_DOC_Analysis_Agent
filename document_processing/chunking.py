"""Split page text into overlapping chunks that never cross a page boundary,
so every chunk can be cited with a single page number."""
from __future__ import annotations


def chunk_pages(pages: list[tuple[int, str]], max_words: int = 120, overlap: int = 30) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    step = max_words - overlap
    for page_no, text in pages:
        words = text.split()
        if not words:
            continue
        for start in range(0, len(words), step):
            piece = words[start : start + max_words]
            out.append((page_no, " ".join(piece)))
            if start + max_words >= len(words):
                break
    return out
