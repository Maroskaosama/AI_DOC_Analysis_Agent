"""Detection-only check for text that reads like an instruction to the agent (prompt injection).

Phase 3 uses it for monitoring: matches are counted (aidoc_injection_flags) and put on spans so the
"injection attempts" alert can fire from simulator traffic. It does not block anything; the input/output
guards that block and the attack-success-rate measurement are Phase 4 (C12).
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
}


def suspicious(text: str) -> list[str]:
    """Names of the patterns the text matches (empty list: nothing suspicious)."""
    if not text:
        return []
    return [name for name, pat in PATTERNS.items() if pat.search(text)]
