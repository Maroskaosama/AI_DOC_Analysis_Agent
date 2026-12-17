import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Each test gets its own data dir and the fake LLM."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("TOOL_TIMEOUT_S", "2")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    from common.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def make_invoice_pdf(path: Path, due: str = "15 January 2027", extra: str = "") -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    lines = ["INVOICE INV-1001", "Supplier: Nile Office Supplies Ltd", "Invoice date: 1 December 2026",
             f"Payment due date: {due}", "Item: A4 paper boxes  Qty 10  Unit price 12.50 EGP", "Total: 125.00 EGP"]
    if extra:
        lines.append(extra)
    y = 800
    for line in lines:
        c.drawString(50, y, line)
        y -= 20
    c.showPage()
    c.drawString(50, 800, "Terms: late payments incur 2% monthly interest.")
    c.save()
    return path
