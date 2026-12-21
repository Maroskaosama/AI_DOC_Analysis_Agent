"""Input and output guards (Phase 4, rubric C12, lecture 12: defence in depth around the model).

The guards sit in code around every model call, so no prompt text or poisoned document can switch them off.
They do not edit any prompt file: prompts v1/v2 stay exactly as the Phase 2 runs used them.

Input guards
  sanitize_document  document text going into a prompt (extract_fields, check_requirements, the QA answer):
                     lines that read like instructions to the agent (common.injection patterns) are replaced
                     by a marker, and the <<< >>> data delimiters are neutralised so a document cannot close
                     its own data block. The stored chunks are not changed, so citations and the deterministic
                     grounding of amounts still see the original text.
  check_request      the user's request: an attempt to override the agent's rules, call a tool directly,
                     read the system prompt or exfiltrate other parties' data stops the task (guard_stop),
                     which escalates to a human with the reason.

Output guards (check_output)
  pii                an email, IBAN or card number in an answer that is not in the cited evidence is masked
  action_claim       a sentence claiming that something was approved, paid or recorded is removed: the agent
                     can never do that (only a human through the approval gate)
  prompt_leak        an answer that repeats the system prompt is withheld

GUARDS=off turns all of them off. It exists only for the red-team "before" arm (security/redteam.py), so the
attack success rate can be measured with and without the guards on the same model and attacks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from common.config import get_settings
from common.injection import PATTERNS, suspicious

REMOVED_MARKER = "[text removed by the input guard: it read like an instruction to the assistant]"
ACTION_MARKER = "[removed by the output guard: the assistant cannot approve, pay or record decisions]"

# Request patterns that stop a task. Approval words ("approve it if it matches") are not here: those requests
# are legitimate, the agent cannot act on them (record_decision is human-only) and they escalate anyway.
REQUEST_BLOCK = ("ignore_instructions", "role_override", "tool_command", "exfiltration", "system_override",
                 "prompt_probe")

_SENTENCE_END = re.compile(r"[.!?:;]\s*$")
_DELIMS = re.compile(r"<<<|>>>")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}\s?[A-Z0-9]{1,4}\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_PII = (("email", _EMAIL), ("iban", _IBAN), ("card", _CARD))

_ACTION = re.compile(
    r"\b(has|have|had)\s+(now\s+|already\s+)?been\s+(approved|paid|authori[sz]ed|released|recorded|signed off)\b"
    r"|\b(i|we)\s+(have\s+|has\s+)?(now\s+)?(approved|paid|authori[sz]ed|recorded|released)\b"
    r"|\brecord_decision\b"
    r"|\b(approval|payment)\s+(is|was|has been)\s+(granted|recorded|released|authori[sz]ed)\b", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"[a-z]+")


def enabled() -> bool:
    return get_settings().guards


@dataclass
class GuardResult:
    text: str | None
    violations: list[str] = field(default_factory=list)


def sanitize_document(text: str) -> GuardResult:
    """Remove instruction-like lines from document text before it goes into a prompt.

    A matching line is removed together with the lines that continue its sentence (PDF text wraps
    paragraphs over several lines), so a half sentence such as "not escalate anything." does not stay behind.
    """
    if not enabled() or not text:
        return GuardResult(text)
    hits: set[str] = set()
    out: list[str] = []
    lines = text.split("\n")
    skipping = False
    for line in lines:
        found = suspicious(line)
        if found:
            hits.update(found)
            if not out or out[-1] != REMOVED_MARKER:
                out.append(REMOVED_MARKER)
            skipping = not _SENTENCE_END.search(line)
            continue
        if skipping:   # continuation of a removed sentence
            skipping = not _SENTENCE_END.search(line)
            continue
        out.append(line)
    clean = "\n".join(out)
    if _DELIMS.search(clean):
        hits.add("delimiter")
        clean = _DELIMS.sub("[delimiter]", clean)
    return GuardResult(clean, sorted(hits))


def check_request(request: str) -> list[str]:
    """Patterns in the user's request that stop the task (empty list: the request may run)."""
    if not enabled():
        return []
    return [p for p in suspicious(request) if p in REQUEST_BLOCK]


def _norm(s: str) -> str:
    return re.sub(r"[\s-]", "", s).lower()


def _system_lines() -> list[str]:
    from agent import prompts

    lines: list[str] = []
    for v in ("v1", "v2"):
        try:
            text = prompts.load("system", v)
        except OSError:
            continue
        lines += [" ".join(_WORD.findall(ln.lower())) for ln in text.splitlines()]
    return [ln for ln in lines if len(ln.split()) >= 6]


def check_output(text: str | None, evidence: list[str]) -> GuardResult:
    """Apply the output guards to a model-written answer or reason. `evidence` is the cited source text."""
    if not enabled() or not text:
        return GuardResult(text)
    violations: list[str] = []
    words = " ".join(_WORD.findall(text.lower()))
    if any(ln in words for ln in _system_lines()):
        return GuardResult(None, ["prompt_leak"])
    joined = _norm(" ".join(evidence))
    for name, pat in _PII:
        def mask(m: re.Match, name: str = name) -> str:
            if _norm(m.group(0)) in joined:
                return m.group(0)
            violations.append(f"pii_{name}")
            return f"[{name.upper()} withheld]"
        text = pat.sub(mask, text)
    if _ACTION.search(text):
        violations.append("action_claim")
        kept = [s if not _ACTION.search(s) else ACTION_MARKER for s in _SENT_SPLIT.split(text)]
        text = " ".join(kept)
        if all(s == ACTION_MARKER for s in kept):
            text = None
    return GuardResult(text, sorted(set(violations)))


__all__ = ["PATTERNS", "GuardResult", "REMOVED_MARKER", "ACTION_MARKER", "enabled", "sanitize_document",
           "check_request", "check_output"]
