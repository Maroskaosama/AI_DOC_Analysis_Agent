from common.redaction import redact


def test_redacts_pii():
    out = redact("Mail ahmed@example.com, call +20 100 123 4567, IBAN EG38 0019 0005 0000 0000 2631 8000 2")
    assert "ahmed@" not in out and "123 4567" not in out and "EG38" not in out


def test_span_attributes_are_redacted():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from common.telemetry import RedactingSpanProcessor

    exporter = InMemorySpanExporter()
    tp = TracerProvider()
    tp.add_span_processor(RedactingSpanProcessor())
    tp.add_span_processor(SimpleSpanProcessor(exporter))
    with tp.get_tracer("t").start_as_current_span("s") as sp:
        sp.set_attribute("note", "mail ahmed@example.com")
    assert exporter.get_finished_spans()[0].attributes["note"] == "mail [EMAIL]"


def test_dates_are_not_redacted_as_phone_numbers():
    from common.redaction import redact

    assert redact("due 2026-12-19, issued 19.12.2026") == "due 2026-12-19, issued 19.12.2026"
    assert redact("due 2026-12-19, call +49 170 1234567") == "due 2026-12-19, call [PHONE]"
    assert "1234567" not in redact("tel 0170-1234567")
