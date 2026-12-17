"""Turn PDF / DOCX / XLSX files into a list of (page_number, text).

"Page" means: a real page for PDF, a block of ~40 paragraphs for DOCX
(DOCX has no fixed pages), and one sheet for XLSX.
"""
from __future__ import annotations

from pathlib import Path


class ParseError(Exception):
    pass


def parse_pdf(path: Path, max_pages: int) -> list[tuple[int, str]]:
    import pymupdf

    try:
        doc = pymupdf.open(path)
    except Exception as e:  # corrupted file
        raise ParseError(f"cannot open PDF: {e}") from e
    if doc.page_count > max_pages:
        raise ParseError(f"PDF has {doc.page_count} pages, limit is {max_pages}")
    pages = [(i + 1, page.get_text("text")) for i, page in enumerate(doc)]
    doc.close()
    return pages


def parse_docx(path: Path, max_pages: int, paras_per_page: int = 40) -> list[tuple[int, str]]:
    import docx

    try:
        d = docx.Document(str(path))
    except Exception as e:
        raise ParseError(f"cannot open DOCX: {e}") from e
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            lines.append(" | ".join(c.text.strip() for c in row.cells))
    pages = []
    for i in range(0, max(len(lines), 1), paras_per_page):
        pages.append((len(pages) + 1, "\n".join(lines[i : i + paras_per_page])))
    if len(pages) > max_pages:
        raise ParseError(f"DOCX too long ({len(pages)} sections)")
    return pages


def parse_xlsx(path: Path, max_pages: int, max_rows: int = 5000) -> list[tuple[int, str]]:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as e:
        raise ParseError(f"cannot open XLSX: {e}") from e
    pages = []
    for idx, ws in enumerate(wb.worksheets, start=1):
        if idx > max_pages:
            raise ParseError("too many sheets")
        rows = []
        for r, row in enumerate(ws.iter_rows(values_only=True)):
            if r >= max_rows:
                raise ParseError(f"sheet {ws.title!r} exceeds {max_rows} rows")
            cells = ["" if v is None else str(v) for v in row]
            if any(cells):
                rows.append(" | ".join(cells))
        pages.append((idx, f"[sheet: {ws.title}]\n" + "\n".join(rows)))
    wb.close()
    return pages


PARSERS = {".pdf": parse_pdf, ".docx": parse_docx, ".xlsx": parse_xlsx}

MAGIC = {
    ".pdf": [b"%PDF"],
    ".docx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
}


def sniff_ok(path: Path) -> bool:
    """Reject files whose content does not match their extension."""
    head = path.read_bytes()[:8]
    return any(head.startswith(m) for m in MAGIC.get(path.suffix.lower(), []))


def parse_file(path: Path, max_pages: int = 200) -> list[tuple[int, str]]:
    ext = path.suffix.lower()
    if ext not in PARSERS:
        raise ParseError(f"unsupported extension {ext}")
    if not sniff_ok(path):
        raise ParseError("file content does not match its extension")
    return PARSERS[ext](path, max_pages)
