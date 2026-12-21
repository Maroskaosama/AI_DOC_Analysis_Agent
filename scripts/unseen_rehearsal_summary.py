"""Unseen-case rehearsal (Dec 21): summarise the four committed `run_case` files without changing them.

Rehearsal only: generated unseen cases (`evaluation.new_case`), run once each with the frozen configuration. Not
the held-out benchmark (M10) and never pooled with it.

    python -m scripts.unseen_rehearsal_summary
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "results" / "unseen_rehearsal"
KEEP = ("case_id", "scenario", "pass", "outcome", "task_success", "routing_ok", "escalation_expected",
        "escalation_got", "escalation_correct", "escalation_reasons", "tool_recall", "tool_precision",
        "requirement_coverage", "hallucinated", "infra_error", "workflow", "status", "plan_source", "plan_error",
        "latency_s", "tokens_used", "errors")


def _rate(rows: list[dict], key: str) -> dict:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return {"n": len(vals), "true": sum(bool(v) for v in vals)}


def summarise(paths: list[Path]) -> dict:
    rows, files = [], []
    for p in sorted(paths):
        d = json.loads(p.read_text())
        r = d["result"]
        files.append({"file": p.name, "run_id": d["run_id"], "created_at": d["created_at"], "model": d["model"],
                      "prompt_version": d["prompt_version"], "git": d["git"], "case_file": d["case_file"],
                      "has_command_field": "command" in d})
        rows.append({k: r.get(k) for k in KEEP} | {"generator": d["case"].get("generator")})
    return {
        "kind": "unseen_rehearsal",
        "note": "Generated unseen cases, one run each; a rehearsal, not the held-out benchmark. n = 4: no rates or "
                "intervals are claimed beyond the counts.",
        "files": files,
        "cases": rows,
        "counts": {k: _rate(rows, k) for k in ("task_success", "pass", "routing_ok", "escalation_correct",
                                                 "hallucinated")},
        "outcomes": {o: sum(r["outcome"] == o for r in rows) for o in sorted({r["outcome"] for r in rows})},
        "latency_s": {r["case_id"]: r["latency_s"] for r in rows},
        "same_commit": len({f["git"]["commit"] for f in files}) == 1,
        "any_dirty": any(f["git"]["dirty"] for f in files),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--dir", type=Path, default=DIR)
    p.add_argument("--out", type=Path, default=DIR / "summary_20261221.json")
    a = p.parse_args(argv)
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: results are append-only, pass --out <new file>")
    rep = {"command": ("python -m scripts.unseen_rehearsal_summary " + " ".join(sys.argv[1:] if argv is None else argv)).strip(),
           **summarise([f for f in a.dir.glob("unseen_*.json")])}
    a.out.write_text(json.dumps(rep, indent=2) + "\n")
    for r in rep["cases"]:
        print(f"{r['case_id']}: pass={r['pass']} outcome={r['outcome']} esc {r['escalation_expected']}->{r['escalation_got']} "
              f"routing={r['routing_ok']} latency={r['latency_s']}")
    print(rep["counts"], "->", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
