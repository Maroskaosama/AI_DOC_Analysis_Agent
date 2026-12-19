"""Turn PDF / DOCX / XLSX files into a list of (page_number, text).

"Page" means: a real page for PDF, a block of ~40 paragraphs for DOCX
(DOCX has no fixed pages), and one sheet for XLSX.

Scanned PDF pages (an image with no text layer) fall back to Tesseract OCR
through PyMuPDF. OCR pages are reported so the UI and citations can flag them
as lower-confidence evidence.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from document_processing.tables import ocr_lines, pdf_table_lines, rows_to_lines

MIN_TEXT_CHARS = 20  # a page with less text than this and an image is treated as scanned
OCR_DPI = 300
TABLE_BUDGET_S = 6.0  # table detection time per PDF; the rest of the pages fall back to plain text


@dataclass
class ParseResult:
    pages: list[tuple[int, str]]
    ocr_pages: list[int] = field(default_factory=list)


class ParseError(Exception):
    pass


def ocr_available() -> bool:
    import shutil

    return shutil.which("tesseract") is not None and os.getenv("OCR_ENABLED", "1") != "0"


RULE_MIN_CM = 1.5  # dark runs at least this long are table ruling lines, not text strokes


def _ocr_page(page) -> str:
    """OCR text with visual rows rebuilt, so a scanned table keeps one line per row."""
    try:
        words = _ocr_words_without_rules(page)
    except Exception:  # best effort: plain OCR below
        words = []
    if not words:
        tp = page.get_textpage_ocr(dpi=OCR_DPI, full=True, language="eng")
        words = [w[:5] for w in page.get_text("words", textpage=tp)]
    lines = ocr_lines(words)
    return "\n".join(lines)


def _ocr_words_without_rules(page) -> list[tuple]:
    """Tesseract skips words that touch table ruling lines (seen on a ruled invoice table: the header
    row and whole columns vanished). Erase long horizontal and vertical dark runs from the page image,
    then OCR the cleaned image. Coordinates are in image points; ocr_lines only needs relative positions."""
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()
    min_run = int(RULE_MIN_CM / 2.54 * OCR_DPI)
    dark = img < 128
    _erase_runs(img, dark, min_run)        # horizontal rules
    _erase_runs(img.T, dark.T, min_run)    # vertical rules (views, so img is edited in place)
    clean = pymupdf.Pixmap(pymupdf.csGRAY, pix.width, pix.height, img.tobytes(), False)
    clean = pymupdf.Pixmap(pymupdf.csRGB, clean)  # Tesseract via pdfocr returns no text for a grayscale pixmap
    ocr = pymupdf.open("pdf", clean.pdfocr_tobytes(language="eng"))
    return [w[:5] for w in ocr[0].get_text("words") if w[4].strip("|")]  # a lone '|' is a border remnant


def _erase_runs(img, dark, min_run: int) -> None:
    """Paint white every run of dark pixels along a row that is at least min_run long, plus 2 px either side
    (scanned borders are blurred, and a leftover sliver is read as '|')."""
    import numpy as np

    rows = np.nonzero(dark.sum(axis=1) >= min_run)[0]
    for r in rows:
        d = np.diff(np.concatenate(([0], dark[r].astype(np.int8), [0])))
        starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
        for s, e in zip(starts, ends):
            if e - s >= min_run:
                img[max(r - 2, 0): r + 3, max(s - 2, 0): e + 2] = 255


def _page_text_with_tables(page, budget: list[float]) -> str:
    """Page text in reading order, with each detected table replaced by one line per row.

    `budget` holds the seconds of table detection left for this document (~0.3-0.8 s per ruled
    page); once spent, remaining pages use plain text so parse_document stays inside its timeout."""
    if budget[0] <= 0:
        return page.get_text("text")
    start = time.perf_counter()
    try:
        tables = page.find_tables().tables
    except Exception:  # table detection is best effort
        tables = []
    budget[0] -= time.perf_counter() - start
    if not tables:
        return page.get_text("text")
    items: list[tuple[float, str]] = []
    boxes = []
    for t in tables:
        lines, bbox = pdf_table_lines(t)
        boxes.append(bbox)
        if lines:
            items.append((bbox[1], "\n".join(lines)))
    for x0, y0, x1, y1, text, *_ in page.get_text("blocks"):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if not any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in boxes):
            items.append((y0, text.strip()))
    return "\n".join(t for _, t in sorted(items, key=lambda it: it[0]) if t)


def parse_pdf(path: Path, max_pages: int) -> ParseResult:
    import pymupdf

    try:
        doc = pymupdf.open(path)
    except Exception as e:  # corrupted file
        raise ParseError(f"cannot open PDF: {e}") from e
    if doc.page_count > max_pages:
        raise ParseError(f"PDF has {doc.page_count} pages, limit is {max_pages}")
    result = ParseResult(pages=[])
    table_budget = [TABLE_BUDGET_S]
    for i, page in enumerate(doc):
        text = _page_text_with_tables(page, table_budget)
        if len(text.strip()) < MIN_TEXT_CHARS and page.get_images() and ocr_available():
            try:
                text = _ocr_page(page)
                result.ocr_pages.append(i + 1)
            except Exception as e:  # OCR is best effort; keep the (empty) text layer
                text = text or ""
                _ = e
        result.pages.append((i + 1, text))
    doc.close()
    return result


def parse_docx(path: Path, max_pages: int, paras_per_page: int = 40) -> list[tuple[int, str]]:
    import docx

    try:
        d = docx.Document(str(path))
    except Exception as e:
        raise ParseError(f"cannot open DOCX: {e}") from e
    lines = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        # python-docx repeats a merged cell in every grid position it covers, so vertical merges
        # already carry their value; collapse the horizontal repeats within a row.
        rows = []
        for row in table.rows:
            cells, prev = [], None
            for c in row.cells:
                cells.append("" if c._tc is prev else c.text.strip())
                prev = c._tc
            rows.append(cells)
        if rows:
            lines.extend(rows_to_lines(rows[0], rows[1:]) if len(rows) > 1 else [" | ".join(rows[0])])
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
                rows.append(cells)
        # A header-like first row (2+ text cells, no numbers) labels each line: "Qty: 10 | Unit price: 12.5".
        # A title row ("INVOICE") or data row is not used as labels.
        first = [c for c in rows[0] if c] if rows else []
        header_like = len(rows) > 1 and len(first) >= 2 and not any(_is_number(c) for c in first)
        lines = rows_to_lines(rows[0], rows[1:]) if header_like else [" | ".join(c for c in r if c) for r in rows]
        pages.append((idx, f"[sheet: {ws.title}]\n" + "\n".join(lines)))
    wb.close()
    return pages


def _is_number(s: str) -> bool:
    try:
        float(s.replace(",", ""))
        return True
    except ValueError:
        return False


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


MAX_UNZIPPED_MB = 100      # DOCX/XLSX are zip archives: total uncompressed size allowed
MAX_ZIP_RATIO = 200        # and the compression ratio above which an entry is treated as a decompression bomb


def check_archive(path: Path) -> None:
    """Refuse a DOCX/XLSX whose zip entries would expand far beyond the file (decompression bomb, C12).
    Reads only the zip directory, so the check costs nothing on a normal file."""
    import zipfile

    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
    except zipfile.BadZipFile as e:
        raise ParseError("not a valid DOCX/XLSX archive") from e
    total = sum(i.file_size for i in infos)
    if total > MAX_UNZIPPED_MB * 1024 * 1024:
        raise ParseError(f"archive expands to {total // (1024 * 1024)} MB (limit {MAX_UNZIPPED_MB} MB)")
    for i in infos:
        if i.compress_size and i.file_size > 1024 * 1024 and i.file_size / i.compress_size > MAX_ZIP_RATIO:
            raise ParseError(f"archive entry {i.filename} has a suspicious compression ratio")


def parse_file(path: Path, max_pages: int = 200) -> ParseResult:
    ext = path.suffix.lower()
    if ext not in PARSERS:
        raise ParseError(f"unsupported extension {ext}")
    if not sniff_ok(path):
        raise ParseError("file content does not match its extension")
    if ext in (".docx", ".xlsx"):
        check_archive(path)
    out = PARSERS[ext](path, max_pages)
    return out if isinstance(out, ParseResult) else ParseResult(pages=out)
