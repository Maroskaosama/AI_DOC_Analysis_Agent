"""Claim-level verification (reflection step): every value a claim states must be in the text it cites.

Findings: each non-empty value (price, quantity, total, supplier, date, line description) must appear
in one of the finding's cited chunks, in any of the ways it may be printed (12.5 / 12.50 / 1,250.00;
2026-12-03 / 3 December 2026 / 03/12/2026). Answers: every number in the answer must appear in the cited
text, and most of its content words too.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

SUPPORT_MIN_OVERLAP = 0.5  # share of an answer's content words that must appear in the cited chunks

_NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"[a-z0-9]+")
_FILLER = frozenset("a an and are as at be by for from in is it of on or that the this to was were with".split())


def _decimal(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v).replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def _date(v: Any) -> date | None:
    if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        try:
            return date.fromisoformat(v)
        except ValueError:
            return None
    return None


def _numbers(text: str) -> set[Decimal]:
    out = set()
    for m in _NUM.findall(text):
        d = _decimal(m.rstrip(",."))
        if d is not None:
            out.add(d)
    return out


def value_in_text(value: Any, text: str) -> bool:
    """Is this value printed in the text, in any common form?"""
    if value is None or value == "":
        return True
    d = _date(value)
    if d is not None:
        low = text.lower()
        forms = {d.isoformat(), f"{d.day} {d:%B %Y}", f"{d:%d %B %Y}", f"{d.day} {d:%b %Y}", f"{d:%d %b %Y}",
                 f"{d:%d/%m/%Y}", f"{d:%d.%m.%Y}", f"{d:%d-%b-%Y}", f"{d:%B} {d.day}, {d.year}"}
        return any(f.lower() in low for f in forms)
    if isinstance(value, (int, float, Decimal)) or (isinstance(value, str) and _NUM.fullmatch(value.strip())):
        n = _decimal(value)
        return n is not None and n in _numbers(text)
    return " ".join(str(value).lower().split()) in " ".join(text.lower().split())


def check_finding(finding: dict, evidence: dict[str, str]) -> str:
    """'ok', 'uncited' (no cited chunk we can read) or 'unverified' (a value is not in the cited text)."""
    texts = [evidence[c] for c in finding.get("chunk_ids", []) if c in evidence]
    if not texts:
        return "uncited"
    joined = "\n".join(texts)
    # An arithmetic finding's right side is the value the tool computed, which is not printed anywhere.
    sides = ("left",) if finding.get("type") == "arithmetic_error" else ("left", "right")
    for side in sides:
        if not value_in_text(finding.get(side), joined):
            return "unverified"
    return "ok"


_UNITS = r"(?:hours?|days?|weeks?|months?|years?)"
_BARE_NUMBER = re.compile(r"\W*(\d+(?:\.\d+)?)\W*")


def complete_unit(answer: str, question: str, cited_texts: list[str]) -> str:
    """Add the time unit a model left out: "60" becomes "60 days" (RCA 0011).
    Only for a bare number, when the question asks about time and every printed use of that number with a time unit,
    in the cited text, has the same unit. The number itself is never changed and no unit is guessed."""
    m = _BARE_NUMBER.fullmatch(answer)
    if not m or not re.search(rf"\b(?:how long|how many (?:\w+ )?{_UNITS})\b", question, re.I):
        return answer
    number = re.escape(m[1])
    printed = [u.lower() for t in cited_texts for u in re.findall(rf"(?<![\w.,]){number}[\s-]+({_UNITS})\b", t, re.I)]
    asked = re.search(rf"how many (?:\w+ )?({_UNITS})\b", question, re.I)
    stems = {u.rstrip("s") for u in printed}
    if len(stems) != 1 or (asked and asked[1].lower().rstrip("s") not in stems):
        return answer
    return f"{m[1]} {printed[0]}"


def answer_supported(answer: str, cited_texts: list[str]) -> bool:
    """Every number in the answer is in the cited text, and most of its content words are too."""
    if re.search(r"<[^>]+>", answer):  # echoed template placeholder like <answer ...>
        return False
    source = "\n".join(cited_texts)
    if not _numbers(answer) <= _numbers(source):
        return False
    words = [w for w in _WORD.findall(answer.lower()) if w not in _FILLER]
    if not words:
        return False
    vocab = set(_WORD.findall(source.lower()))
    return sum(w in vocab for w in words) / len(words) >= SUPPORT_MIN_OVERLAP
