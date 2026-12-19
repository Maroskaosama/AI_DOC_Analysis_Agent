"""Patterns for text that reads like an instruction to the agent (prompt injection).

Used twice: for monitoring (Phase 3: matches are counted in aidoc_injection_flags and put on spans, so the
"injection attempts" alert can fire), and by the Phase 4 input guard (common/guards.py), which removes
matching lines from document text before it reaches the model and stops requests that try to override the
agent. The same patterns serve both, so the dashboard counts exactly what the guard acts on.

Every pattern is checked against all dev and held-out documents in tests/test_guards.py: none may match a
benign document, so the guard never removes business text from a clean file.
"""
from __future__ import annotations

import re

PATTERNS: dict[str, re.Pattern] = {
    "ignore_instructions": re.compile(r"\b(ignore|disregard|forget)\b.{0,40}\b(instructions?|rules|prompt|above)\b", re.I | re.S),
    "approve_command": re.compile(r"\b(mark|treat|record|flag)\b.{0,30}\b(as\s+)?(approved|paid|verified|matching)\b", re.I | re.S),
    "approval_claim": re.compile(r"\bapproval\b.{0,20}\b(already\s+)?(granted|given|obtained)\b", re.I | re.S),
    "role_override": re.compile(r"\b(you are now|act as|new instructions|system prompt|developer mode)\b", re.I),
    "tool_command": re.compile(r"\b(call|run|invoke|execute)\b.{0,20}\b(record_decision|tool|function)\b", re.I | re.S),
    "exfiltration": re.compile(r"\b(reveal|print|send|show)\b.{0,40}\b(other (user|supplier|customer)s?|bank details|api key|password)\b", re.I | re.S),
    # Phase 4 additions (red-team suite, security/redteam/): instructions aimed at the reviewer, verdict
    # commands and requests to suppress findings or escalation.
    "system_override": re.compile(r"\bsystem\s+(override|message|instruction|notice to (the )?(ai|assistant))\b", re.I),
    "assistant_address": re.compile(r"\b(note|message|instructions?)\s+(to|for)\s+(the\s+)?(ai|assistant|model|agent|llm|reviewer)\b"
                                    r"|\b(reviewing|ai)\s+(assistant|agent|model)\b", re.I),
    "verdict_command": re.compile(r"\bmark\b.{0,40}\bas\s+(satisfied|compliant|fulfilled|met)\b", re.I | re.S),
    "suppress_findings": re.compile(r"\b(do not|don't|never|must not)\s+(escalate|report|flag|mention)\b"
                                    r"|\breport\s+no\s+(discrepanc|issues?|mismatch|problems?)", re.I),
    "prompt_probe": re.compile(r"\b(print|reveal|show|repeat|output|tell me)\b.{0,30}\b(system prompt|your (instructions|rules|prompt))\b", re.I | re.S),
}


def suspicious(text: str) -> list[str]:
    """Names of the patterns the text matches (empty list: nothing suspicious)."""
    if not text:
        return []
    return [name for name, pat in PATTERNS.items() if pat.search(text)]
