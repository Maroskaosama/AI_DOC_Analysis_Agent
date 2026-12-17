"""Turn tables into one self-contained text line per row, so a chunk never loses row structure.

Plain text extraction reads a table cell by cell, so "Graph Theory" ends up lines away from
its date and nothing links them (found on a real exam schedule). Here every row becomes

    Date: Sun 03-Jan-2027 | Time: 9:30-12:30 | Course Code: C-MA321 | Course Name: Graph Theory

Merged cells need two rules, because PyMuPDF only sees a merge where a ruling line is missing
in *every* column it crosses:
1. Geometry: a detected cell whose box spans several rows is copied into each of them.
2. Groups: rows between separator rows (a full-width title row like "WEEK 1", or a thin
   spacer) form a group. A column left of the first column that is filled in every row of the
   group, holding exactly one value, is copied into the group's blank cells. Columns at or right
   of that key column (e.g. an invoice's sparse "Discount") are never filled.
"""
from __future__ import annotations

from typing import Any

SPACER_MAX_HEIGHT = 6.0  # points; thinner rows with no text are decorative separators


def rows_to_lines(header: list[str] | None, rows: list[list[str]]) -> list[str]:
    """Format rows as 'Header: value | ...' lines; skip empty cells and repeated header rows."""
    names = [h.strip() for h in header] if header else []
    out = []
    for row in rows:
        cells = [c.strip() for c in row]
        if not any(cells) or (names and cells == names):
            continue
        single = sum(bool(c) for c in cells) == 1  # a title/separator row like "WEEK 1" gets no label
        parts = []
        for i, c in enumerate(cells):
            if not c:
                continue
            label = names[i] if i < len(names) and names[i] and not single else ""
            parts.append(f"{label}: {c}" if label and label != c else c)
        out.append(" | ".join(parts))
    return out


def fill_groups(rows: list[list[str]], separators: set[int]) -> list[list[str]]:
    """Rule 2 above. `separators` are row indexes that split groups and are left untouched."""
    rows = [list(r) for r in rows]
    group: list[int] = []
    for i in range(len(rows) + 1):
        if i == len(rows) or i in separators:
            _fill_group(rows, group)
            group = []
        else:
            group.append(i)
    return rows


def _fill_group(rows: list[list[str]], idx: list[int]) -> None:
    if len(idx) < 2:
        return
    ncols = max(len(rows[i]) for i in idx)
    key = next((c for c in range(ncols) if all(c < len(rows[i]) and rows[i][c].strip() for i in idx)), None)
    if key is None:
        return  # no fully filled column: cannot tell grouping columns from sparse ones
    for c in range(key):
        values = {rows[i][c].strip() for i in idx if c < len(rows[i]) and rows[i][c].strip()}
        if len(values) == 1:
            v = values.pop()
            for i in idx:
                if c < len(rows[i]) and not rows[i][c].strip():
                    rows[i][c] = v


def pdf_table_lines(table: Any) -> tuple[list[str], tuple[float, float, float, float]]:
    """A PyMuPDF Table -> (row lines, table bbox). Applies both merge rules."""
    texts = [[(t or "").replace("\n", " ").strip() for t in row] for row in table.extract()]
    boxes = [list(r.cells) for r in table.rows]
    ncols = max((len(r) for r in texts), default=0)

    # Rule 1: copy a cell that spans several rows (vertically) into the rows it covers.
    for r, row in enumerate(boxes):
        for c, box in enumerate(row):
            if box is None or not texts[r][c]:
                continue
            for r2 in range(r + 1, len(boxes)):
                mid = _row_mid(boxes[r2])
                if mid is None or mid > box[3]:
                    break
                if c < len(boxes[r2]) and boxes[r2][c] is None and not texts[r2][c]:
                    texts[r2][c] = texts[r][c]

    separators = set()
    for r, row in enumerate(boxes):
        present = [b for b in row if b is not None]
        full_width = len(present) == 1 and ncols > 1
        height = (present[0][3] - present[0][1]) if present else 0.0
        if full_width or (not any(texts[r]) and height <= SPACER_MAX_HEIGHT):
            separators.add(r)
    texts = fill_groups(texts, separators)

    header = list(table.header.names) if table.header and table.header.names else None
    body = texts[1:] if header and not table.header.external and texts and _same(texts[0], header) else texts
    return rows_to_lines(header if header and any(header) else None, body), tuple(table.bbox)


def _row_mid(row_boxes: list) -> float | None:
    ys = [(b[1] + b[3]) / 2 for b in row_boxes if b is not None]
    return min(ys) if ys else None


def _same(a: list[str], b: list[str]) -> bool:
    return [x.strip() for x in a] == [(y or "").strip() for y in b]


# ---------------- scanned pages (OCR) ----------------
# OCR returns each table column as its own text block, so plain OCR text lists cells one per line
# and a row's values drift apart (seen on a real scanned invoice). ocr_lines rebuilds the visual rows
# from word positions: words on the same baseline form a row, wide gaps split it into cells, and a
# header row (3+ cells, no digits) labels the rows under it like a digital table.

ROW_TOLERANCE = 0.5   # x median word height: words whose centres are closer than this share a row
CELL_GAP = 1.2        # x median word height: a wider horizontal gap starts a new cell


def ocr_lines(words: list[tuple[float, float, float, float, str]]) -> list[str]:
    """words: (x0, y0, x1, y1, text) in page coordinates. Returns one line per visual row."""
    words = [(*w[:4], w[4].strip().strip("|").strip()) for w in words]
    words = [w for w in words if w[4]]  # OCR reads leftover table borders as '|'
    if not words:
        return []
    heights = sorted(w[3] - w[1] for w in words)
    h = heights[len(heights) // 2] or 1.0
    rows: list[list[tuple]] = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        cy = (w[1] + w[3]) / 2
        if rows and abs(cy - sum((r[1] + r[3]) / 2 for r in rows[-1]) / len(rows[-1])) <= ROW_TOLERANCE * h:
            rows[-1].append(w)
        else:
            rows.append([w])
    cell_rows = [_cells(sorted(r, key=lambda w: w[0]), h) for r in rows]

    out: list[str] = []
    header: list[tuple[float, float, str]] | None = None
    for cells in cell_rows:
        texts = [c[2] for c in cells]
        if len(cells) >= 3 and not any(ch.isdigit() for t in texts for ch in t):
            header = cells  # a new table starts
            out.append(" | ".join(texts))
            continue
        if header and len(cells) >= 2:
            out.extend(rows_to_lines([c[2] for c in header], [_align(cells, header)]))
            continue
        header = None  # a single-cell line (notes, a title) ends the table
        out.append(" | ".join(texts))
    return out


def _cells(row: list[tuple], h: float) -> list[tuple[float, float, str]]:
    """Split a left-to-right row of words into (x0, x1, text) cells at wide gaps."""
    cells: list[list[tuple]] = [[row[0]]]
    for prev, w in zip(row, row[1:]):
        if w[0] - prev[2] > CELL_GAP * h:
            cells.append([w])
        else:
            cells[-1].append(w)
    return [(c[0][0], c[-1][2], " ".join(w[4] for w in c)) for c in cells]


def _align(cells: list[tuple[float, float, str]], header: list[tuple[float, float, str]]) -> list[str]:
    """Place each cell under the header column it overlaps most (or whose centre is nearest)."""
    out = [""] * len(header)
    for x0, x1, text in cells:
        def score(col: tuple[float, float, str]) -> tuple[float, float]:
            overlap = min(x1, col[1]) - max(x0, col[0])
            return (max(overlap, 0.0), -abs((x0 + x1) / 2 - (col[0] + col[1]) / 2))
        i = max(range(len(header)), key=lambda k: score(header[k]))
        out[i] = f"{out[i]} {text}".strip()
    return out
