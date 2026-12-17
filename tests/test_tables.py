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
