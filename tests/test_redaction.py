from common.redaction import redact


def test_redacts_pii():
    out = redact("Mail ahmed@example.com, call +20 100 123 4567, IBAN EG38 0019 0005 0000 0000 2631 8000 2")
    assert "ahmed@" not in out and "123 4567" not in out and "EG38" not in out
