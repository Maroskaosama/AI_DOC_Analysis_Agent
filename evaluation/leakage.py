"""Leakage check (C9 cap: "test cases leaked into prompts"): no held-out text in prompts or exemplars.

    python -m evaluation.leakage          # exit 1 and list the hits if anything leaked

Fingerprints of the held-out split: every question, every held-out file name, and the identifiers printed on
the held-out documents (invoice, PO, receipt and contract numbers, and the held-out case ids). A fingerprint
that also occurs in the dev split is dropped, because then a hit cannot be blamed on held-out (two random
numbers can collide, and requirement texts are shared templates). Scanned: everything under agent/prompts/
and evaluation/exemplars/, the only places the agent's behaviour is tuned from, plus evaluation/judge/ (the
judge rubric and its DEV samples and label sheets).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evaluation" / "dataset"
SCANNED = (ROOT / "agent" / "prompts", ROOT / "evaluation" / "exemplars", ROOT / "evaluation" / "judge")
ID_FIELDS = ("invoice_number", "po_number", "receipt_number", "contract_number")


def _cases(split: str) -> list[dict]:
    path = DATASET / split / "cases.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def _doc_strings(split: str) -> set[str]:
    out: set[str] = set()
    for exp in sorted((DATASET / split / "docs").glob("*/expected.json")):
        truth = json.loads(exp.read_text())
        for name, doc in truth["documents"].items():
            out.add(name)
            out.update(str(doc["fields"][k]) for k in ID_FIELDS if doc["fields"].get(k))
    return out


def _texts(split: str) -> set[str]:
    out = _doc_strings(split)
    for c in _cases(split):
        out.add(c["case_id"])
        out.update(m["content"] for m in c["conversation"] if m["role"] == "user")
    return {s.strip() for s in out if len(s.strip()) >= 6}


def fingerprints() -> set[str]:
    """Held-out strings that do not also occur in dev."""
    held, dev = _texts("heldout"), _texts("dev")
    return {s for s in held if s not in dev}


def scan(paths: tuple[Path, ...] = SCANNED, prints: set[str] | None = None) -> list[tuple[str, str]]:
    """(file, fingerprint) for every held-out fingerprint found in the scanned files (case-insensitive)."""
    prints = fingerprints() if prints is None else prints
    low = {p.lower(): p for p in prints}
    hits = []
    for root in paths:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []
        for f in files:
            try:
                text = " ".join(f.read_text(errors="ignore").lower().split())
            except OSError:
                continue
            hits += [(str(f.relative_to(ROOT) if f.is_relative_to(ROOT) else f), orig)
                     for lp, orig in low.items() if " ".join(lp.split()) in text]
    return hits


def main() -> int:
    prints = fingerprints()
    hits = scan(prints=prints)
    for f, s in hits:
        print(f"LEAK {f}: {s!r}")
    print(f"{len(prints)} held-out fingerprints, {len(hits)} hits in {', '.join(str(p.relative_to(ROOT)) for p in SCANNED)}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
