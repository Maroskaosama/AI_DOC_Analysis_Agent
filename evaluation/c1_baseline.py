"""C1 manual baseline: score the timing-study sheet (docs/timing_sheet.md) the user recorded by hand.

    python -m evaluation.c1_baseline                       # -> results/c1_baseline_<stamp>.json (append-only)

The sheet `evaluation/user_study/c1_baseline.csv` holds one row per tester, exactly as recorded: minutes and
differences found for task A (invoice vs PO, 3 differences) and task B (invoice vs delivery receipt, 2), and
the tester's false alarms over both tasks (the sheet records them per tester, not per task, so they are never
split between A and B here). Nothing is simulated or imputed; the output is marked "kind": "human".

recall    = differences found / differences in the answer key (3 per task A, 2 per task B)
precision = found / (found + false alarms)
time      = median minutes per task, over every tester x task; also per task
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

from evaluation.user_study import MANUAL_KEY, TESTER

ROOT = Path(__file__).resolve().parents[1]
SHEET = ROOT / "evaluation" / "user_study" / "c1_baseline.csv"
RESULTS = ROOT / "results"
FIELDS = ["tester", "background", "task_a_minutes", "task_a_found", "task_b_minutes", "task_b_found",
          "false_alarms", "calculator"]


def read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    errors = []
    for i, r in enumerate(rows, 2):
        if list(r) != FIELDS:
            errors.append(f"line {i}: columns must be {FIELDS}")
            continue
        if not TESTER.match(r["tester"].strip()):
            errors.append(f"line {i}: tester must be a code like T1")
        for col, cap in (("task_a_found", MANUAL_KEY["A"]), ("task_b_found", MANUAL_KEY["B"])):
            v = float(r[col])
            if not 0 <= v <= cap:
                errors.append(f"line {i}: {col} {v:g} outside 0..{cap}")
        for col in ("task_a_minutes", "task_b_minutes", "false_alarms"):
            if float(r[col]) < 0:
                errors.append(f"line {i}: {col} is negative")
        if r["calculator"].strip().lower() not in ("yes", "no"):
            errors.append(f"line {i}: calculator must be Yes or No")
    if errors:
        raise SystemExit("fix the sheet first:\n  " + "\n  ".join(errors))
    return rows


def score(rows: list[dict]) -> dict:
    n = len(rows)
    found = sum(float(r["task_a_found"]) + float(r["task_b_found"]) for r in rows)
    expected = n * (MANUAL_KEY["A"] + MANUAL_KEY["B"])
    fa = sum(float(r["false_alarms"]) for r in rows)
    recall = found / expected
    precision = found / (found + fa) if found + fa else None
    f1 = 2 * precision * recall / (precision + recall) if precision else None
    a = [float(r["task_a_minutes"]) for r in rows]
    b = [float(r["task_b_minutes"]) for r in rows]
    return {
        "kind": "human",
        "note": "Real testers timed by hand (docs/timing_sheet.md). Nothing simulated or imputed.",
        "n_testers": n,
        "testers": [{"tester": r["tester"], "background": r["background"], "calculator": r["calculator"]} for r in rows],
        "differences_expected": expected, "differences_found": found, "false_alarms": fa,
        "recall": round(recall, 4), "precision": round(precision, 4) if precision is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "median_minutes_per_task": statistics.median(a + b),
        "task_a": {"name": "invoice vs PO (3 differences)", "median_minutes": statistics.median(a),
                   "recall": round(sum(float(r["task_a_found"]) for r in rows) / (n * MANUAL_KEY["A"]), 4)},
        "task_b": {"name": "invoice vs delivery receipt (2 differences)", "median_minutes": statistics.median(b),
                   "recall": round(sum(float(r["task_b_found"]) for r in rows) / (n * MANUAL_KEY["B"]), 4)},
        "calculator_used": sum(r["calculator"].strip().lower() == "yes" for r in rows),
        "false_alarm_unit": "per tester over tasks A and B together (as recorded)",
    }


def main(argv: list[str] | None = None) -> int:
    from evaluation.run_eval import refuse_overwrite

    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sheet", type=Path, default=SHEET)
    p.add_argument("--out", type=Path, default=None)
    a = p.parse_args(argv)
    rep = score(read(a.sheet))
    rep["source"] = str(a.sheet.relative_to(ROOT)) if a.sheet.is_relative_to(ROOT) else str(a.sheet)
    rep["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rep["command"] = "python -m evaluation.c1_baseline" + ("" if a.sheet == SHEET else f" --sheet {rep['source']}")
    out = a.out or RESULTS / f"c1_baseline_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    refuse_overwrite(out, False)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=2) + "\n")
    print(f"{rep['n_testers']} testers: recall {rep['recall']:.2%}, precision {rep['precision']:.2%}, "
          f"F1 {rep['f1']:.2%}, median {rep['median_minutes_per_task']:g} min per task "
          f"(A {rep['task_a']['median_minutes']:g}, B {rep['task_b']['median_minutes']:g})\n-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
