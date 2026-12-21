"""PII redaction applied to anything leaving the process (logs, span attributes)."""
import re

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}\s?[A-Z0-9]{1,4}\b"), "[IBAN]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[CARD]"),
    (re.compile(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)"), "[PHONE]"),
]


# Dates look like phone numbers to the pattern above ("2026-12-19"); they are document facts, not PII, and the
# traces need them (due dates, RCAs), so a match that is exactly a date is kept.
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}[./-]\d{1,2}[./-]\d{4}")


def _phone(m: re.Match) -> str:
    return m.group(0) if _DATE.fullmatch(m.group(0)) else "[PHONE]"


def redact(text: str) -> str:
    if not text:
        return text
    for pattern, repl in _PATTERNS:
        text = pattern.sub(_phone if repl == "[PHONE]" else repl, text)
    return text
