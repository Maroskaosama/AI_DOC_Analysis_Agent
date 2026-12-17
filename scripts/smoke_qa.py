"""Phase 0 gate: one cited Q&A through app -> MCP -> LLM, inside the running compose stack.

    docker compose exec app python -m scripts.smoke_qa            # real model
    LLM_MODEL=fake ... (CI)                                       # deterministic stand-in

Exits non-zero unless the answer is correct ("15 January 2027") and cites the document."""
import asyncio
import json
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from agent.graph import run_task
from common.config import get_settings
from common.telemetry import setup_telemetry

USER = "smoke"
QUESTION = "What is the payment due date?"


def make_invoice_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for line in ["INVOICE INV-1001", "Supplier: Nile Office Supplies Ltd", "Invoice date: 1 December 2026",
                 "Payment due date: 15 January 2027", "Item: A4 paper boxes  Qty 10  Unit price 12.50 EGP",
                 "Total: 125.00 EGP"]:
        c.drawString(50, y, line)
        y -= 20
    c.showPage()
    c.drawString(50, 800, "Terms: late payments incur 2% monthly interest.")
    c.save()
    return path


def main() -> int:
    setup_telemetry("aidoc-app")
    make_invoice_pdf(get_settings().upload_dir / USER / "inv.pdf")
    st = asyncio.run(run_task(USER, QUESTION, ["inv.pdf"]))
    print(json.dumps({k: st.get(k) for k in ("workflow", "status", "answer", "citations", "confidence",
                                              "errors", "tokens_used", "latency_s")}, indent=1, default=str))
    from opentelemetry import trace

    getattr(trace.get_tracer_provider(), "force_flush", lambda: None)()  # make the trace visible in Grafana
    ans = (st.get("answer") or "").lower()
    if st.get("status") != "answered" or not st.get("citations"):
        print("SMOKE FAILED: no cited answer")
        return 1
    if "2027" not in ans or "jan" not in ans:
        print(f"SMOKE FAILED: wrong answer {ans!r}")
        return 1
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
