"""Table-aware parsing: each row stays one self-contained line, merged cells reach every row."""
from document_processing.chunking import chunk_pages
from document_processing.parsers import parse_file
from document_processing.tables import fill_groups, rows_to_lines


def test_rows_become_labelled_lines():
    lines = rows_to_lines(["Item", "Qty", "Price"], [["Paper", "10", "12.50"], ["Item", "Qty", "Price"], ["WEEK 1", "", ""]])
    assert lines == ["Item: Paper | Qty: 10 | Price: 12.50", "WEEK 1"]  # repeated header dropped, title row unlabelled


def test_group_fill_copies_merged_values_left_of_the_key_column():
    # Exam-schedule shape: the date is printed once (in the middle row) for a 3-row group.
    rows = [["", "9:30", "C-MA321", "Graph Theory"],
            ["Sun 03-Jan", "", "C-DE414", "Databases"],
            ["", "11:30", "C-MA213", "Discrete"],
            ["WEEK 2", "", "", ""],
            ["Sat 09-Jan", "9:30", "C-ST211", "Statistics"]]
    out = fill_groups(rows, separators={3})
    assert [r[0] for r in out] == ["Sun 03-Jan", "Sun 03-Jan", "Sun 03-Jan", "WEEK 2", "Sat 09-Jan"]
    assert out[1][1] == ""  # two different times in the group: ambiguous, left alone


def test_group_fill_never_touches_sparse_columns_right_of_the_key():
    # Invoice shape: Description is filled in every row, so the sparse Discount column is data, not a merge.
    rows = [["Paper", "10", "5%"], ["Stapler", "2", ""], ["Toner", "1", ""]]
    assert fill_groups(rows, separators=set()) == rows


def test_chunks_never_split_a_table_row():
    row_lines = [f"Description: item {i} | Qty: {i} | Unit price: {i}.50 | Line total: {i * 2}.00 EGP" for i in range(40)]
    chunks = chunk_pages([(1, "\n".join(row_lines))], max_words=60, overlap=15)
    assert len(chunks) > 1
    for _, text in chunks:
        for line in text.splitlines():
            assert line in row_lines  # every line in every chunk is a complete row
    assert chunks[1][1].splitlines()[0] in chunks[0][1]  # consecutive chunks overlap by whole lines


def test_pdf_merged_cells_reach_every_row(tmp_path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    data = [["Date", "Time", "Course Code", "Course Name"],
            ["Sun 03-Jan-2027", "9:30-12:30", "C-MA321", "Graph Theory"],
            ["", "", "C-DE414", "Databases"],
            ["", "9:30-11:30", "C-MA213", "Discrete Structures"],
            ["Mon 04-Jan-2027", "9:30-11:30", "HUM126", "Critical Thinking"]]
    table = Table(data)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                               ("SPAN", (0, 1), (0, 3)), ("SPAN", (1, 1), (1, 2)), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    path = tmp_path / "schedule.pdf"
    SimpleDocTemplate(str(path), pagesize=A4).build([table])

    text = parse_file(path).pages[0][1]
    assert "Date: Sun 03-Jan-2027 | Time: 9:30-12:30 | Course Code: C-MA321 | Course Name: Graph Theory" in text
    assert "Date: Sun 03-Jan-2027 | Time: 9:30-12:30 | Course Code: C-DE414 | Course Name: Databases" in text
    assert "Date: Sun 03-Jan-2027 | Time: 9:30-11:30 | Course Code: C-MA213 | Course Name: Discrete Structures" in text


def test_docx_vertical_merge_repeats_the_value(tmp_path):
    import docx

    d = docx.Document()
    t = d.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("Date", "Course"), ("Sun 03-Jan", "Graph Theory"), ("", "Databases")]):
        t.cell(r, 0).text, t.cell(r, 1).text = a, b
    t.cell(1, 0).merge(t.cell(2, 0))
    path = tmp_path / "s.docx"
    d.save(path)
    text = parse_file(path).pages[0][1]
    assert "Date: Sun 03-Jan | Course: Databases" in text


def test_xlsx_header_row_labels_lines_but_a_title_row_does_not(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    for row in [["Description", "Qty", "Unit price"], ["A4 paper boxes", 10, 12.5]]:
        ws.append(row)
    titled = wb.create_sheet("t")
    for row in [["INVOICE INV-1001"], ["Total", 125]]:
        titled.append(row)
    path = tmp_path / "inv.xlsx"
    wb.save(path)
    pages = parse_file(path).pages
    assert "Description: A4 paper boxes | Qty: 10 | Unit price: 12.5" in pages[0][1]
    assert "Total | 125" in pages[1][1] and "INVOICE INV-1001:" not in pages[1][1]


# ---------------- scanned tables (OCR word boxes) ----------------

def _words(row_y, *cells):
    """Word boxes for one visual row: cells are (x0, text); words inside a cell are 4 pt apart."""
    out = []
    for x, text in cells:
        for word in text.split():
            out.append((x, row_y, x + 6 * len(word), row_y + 10, word))
            x += 6 * len(word) + 4
    return out


def test_ocr_rows_are_rebuilt_and_labelled_under_their_header():
    from document_processing.tables import ocr_lines

    # OCR reports each column as its own block; only the coordinates tie a row together.
    words = (_words(100, (50, "Item"), (180, "Description"), (400, "Unit Price"), (520, "Quantity"), (620, "Amount"))
             + _words(130, (50, "Service"), (180, "Example of service"), (420, "25.00"), (540, "4.00"), (630, "100.00"))
             + _words(160, (50, "Discount"), (180, "Example of discount"), (410, "-100.00"), (540, "1.00"), (625, "-100.00"))
             + _words(200, (50, "NOTES: thank you for your business"))
             + _words(230, (400, "Total"), (630, "500.00")))
    import random
    random.Random(1).shuffle(words)  # block order from OCR is arbitrary
    assert ocr_lines(words) == [
        "Item | Description | Unit Price | Quantity | Amount",
        "Item: Service | Description: Example of service | Unit Price: 25.00 | Quantity: 4.00 | Amount: 100.00",
        "Item: Discount | Description: Example of discount | Unit Price: -100.00 | Quantity: 1.00 | Amount: -100.00",
        "NOTES: thank you for your business",   # a single-cell line ends the table
        "Total | 500.00",                       # not labelled with the item columns
    ]


def test_ocr_rows_with_digits_are_not_mistaken_for_a_header():
    from document_processing.tables import ocr_lines

    words = _words(100, (50, "456 Example Street"), (300, "Invoice Date"), (450, "08/19/2020")) + \
        _words(130, (50, "Boston"), (300, "Due Date"), (450, "09/19/2020"))
    assert ocr_lines(words) == ["456 Example Street | Invoice Date | 08/19/2020", "Boston | Due Date | 09/19/2020"]


def test_scanned_table_keeps_its_rows(tmp_path):
    """End to end with Tesseract: a ruled table rendered to an image-only PDF."""
    import shutil

    import pymupdf
    import pytest

    if not shutil.which("tesseract"):
        pytest.skip("tesseract not installed")
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    src = tmp_path / "src.pdf"
    t = Table([["Item", "Description", "Unit Price", "Quantity", "Amount"],
               ["Service", "Consulting hours", "25.00", "4.00", "100.00"],
               ["Discount", "Loyalty discount", "-100.00", "1.00", "-100.00"]], colWidths=[70, 160, 80, 70, 80])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    SimpleDocTemplate(str(src), pagesize=A4).build([t])
    pix = pymupdf.open(src)[0].get_pixmap(dpi=200)
    out = pymupdf.open()
    page = out.new_page()
    page.insert_image(page.rect, stream=pix.tobytes("jpeg"))
    scan = tmp_path / "scan.pdf"
    out.save(scan)

    res = parse_file(scan)
    assert res.ocr_pages == [1]
    text = res.pages[0][1]
    assert "Item: Service | Description: Consulting hours | Unit Price: 25.00 | Quantity: 4.00 | Amount: 100.00" in text
    assert "Unit Price: -100.00" in text and "Amount: -100.00" in text


# ---------------- CIS Final Exam Schedule (Fall 2026) shape ----------------

def _build_cis_exam_schedule_pdf(path):
    """Build a self-contained PDF matching CIS_Final Exam Schedule_Fall 2026 for Students.pdf."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    data = [
        ["Date", "Time", "Course Code", "Course Name"],
        ["Thu 31-Dec-2026", "12:00-2:00", "HUM011", "English Fundamentals"],
        ["", "", "HUM111", "English"],
        ["WEEK 1", "", "", ""],
        ["Sun 03-Jan-2027", "9:30-12:30", "C-MA321", "Graph Theory"],
        ["", "", "C-DE414", "Architecture and Implementation of Database Management Systems"],
        ["", "9:30-11:30", "C-MA213", "Discrete Structures"],
        ["WEEK 2", "", "", ""],
        ["Mon 11-Jan-2027", "9:30-12:30", "C-DE312", "Introduction to Database Systems"],
        ["", "", "C-AI424", "Natural Language Processing"],
        ["WEEK 3", "", "", ""],
        ["Mon 18-Jan-2027", "9:30-11:30", "C-MA111", "Calculus I"],
        ["", "9:30-12:30", "C-CS495", "Selected Topics in Computer Science-1 [Agnetic AI]"],
        ["", "", "", "Selected Topics in Computer Science-1 [Agnetic Software Engineering]"],
        ["", "", "", "Selected Topics in Computer Science-1 [Ml in Cybersecurity]"],
        ["Wed 20-Jan-2027", "9:30-11:30", "HUM221", "Entrepreneurship"],
        ["", "9:30-12:30", "C-MA425", "Cryptology and Number Theory"],
    ]
    t = Table(data, colWidths=[75, 55, 55, 315])
    t.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("SPAN", (0, 1), (0, 2)),    # Thu 31-Dec-2026
        ("SPAN", (1, 1), (1, 2)),    # 12:00-2:00
        ("SPAN", (0, 3), (3, 3)),    # WEEK 1
        ("SPAN", (0, 4), (0, 6)),    # Sun 03-Jan-2027
        ("SPAN", (1, 4), (1, 5)),    # 9:30-12:30
        ("SPAN", (0, 7), (3, 7)),    # WEEK 2
        ("SPAN", (0, 8), (0, 9)),    # Mon 11-Jan-2027
        ("SPAN", (1, 8), (1, 9)),    # 9:30-12:30
        ("SPAN", (0, 10), (3, 10)),  # WEEK 3
        ("SPAN", (0, 11), (0, 14)),  # Mon 18-Jan-2027
        ("SPAN", (1, 12), (1, 14)),  # 9:30-12:30
        ("SPAN", (2, 12), (2, 14)),  # C-CS495 merged across 3 topics
        ("SPAN", (0, 15), (0, 16)),  # Wed 20-Jan-2027
    ]))
    SimpleDocTemplate(str(path), pagesize=A4).build([t])
    return path


def test_cis_exam_schedule_merged_date_time_and_course_code(tmp_path):
    path = _build_cis_exam_schedule_pdf(tmp_path / "CIS_Final_Exam_Schedule_Fall_2026.pdf")
    text = parse_file(path).pages[0][1]

    # Merged Date + Time across 2 rows
    assert "Date: Thu 31-Dec-2026 | Time: 12:00-2:00 | Course Code: HUM111 | Course Name: English" in text
    # Two different times inside one merged Date
    assert "Date: Sun 03-Jan-2027 | Time: 9:30-12:30 | Course Code: C-DE414" in text
    assert "Date: Sun 03-Jan-2027 | Time: 9:30-11:30 | Course Code: C-MA213 | Course Name: Discrete Structures" in text
    # Merged Date + Time + Course Code (C-CS495) across 3 topics
    assert (
        "Date: Mon 18-Jan-2027 | Time: 9:30-12:30 | Course Code: C-CS495 | "
        "Course Name: Selected Topics in Computer Science-1 [Agnetic AI]"
    ) in text
    assert (
        "Date: Mon 18-Jan-2027 | Time: 9:30-12:30 | Course Code: C-CS495 | "
        "Course Name: Selected Topics in Computer Science-1 [Ml in Cybersecurity]"
    ) in text
    # Separate time on the same merged Date (Wed 20-Jan-2027)
    assert "Date: Wed 20-Jan-2027 | Time: 9:30-12:30 | Course Code: C-MA425 | Course Name: Cryptology and Number Theory" in text


def test_cis_exam_schedule_parse_and_search_retrieval(tmp_path):
    from common.config import get_settings
    from mcp_server import tools

    s = get_settings()
    user_id = "student_1"
    upload_dir = s.upload_dir / user_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    filename = "CIS_Final_Exam_Schedule_Fall_2026.pdf"
    _build_cis_exam_schedule_pdf(upload_dir / filename)

    parsed = tools.parse_document({"user_id": user_id, "filename": filename})
    assert parsed.ok, parsed.error
    doc_id = parsed.data["doc_id"]

    nlp = tools.search_document({"user_id": user_id, "query": "Natural Language Processing", "doc_ids": [doc_id]})
    assert nlp.ok and nlp.data["chunks"]
    assert any("Mon 11-Jan-2027" in c["text"] and "C-AI424" in c["text"] for c in nlp.data["chunks"])

    cs495 = tools.search_document({"user_id": user_id, "query": "C-CS495 Agnetic AI", "doc_ids": [doc_id]})
    assert cs495.ok and cs495.data["chunks"]
    assert any("Mon 18-Jan-2027" in c["text"] and "9:30-12:30" in c["text"] for c in cs495.data["chunks"])

    missing = tools.search_document({"user_id": user_id, "query": "Quantum Computing", "doc_ids": [doc_id]})
    assert missing.ok
    assert not any("Quantum Computing" in c["text"] for c in missing.data["chunks"])
