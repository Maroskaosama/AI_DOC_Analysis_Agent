"""Case-level before/after table for two eval runs on the same cases (C9/C11 evidence for the RCAs).

    python -m scripts.before_after_cases results/models_dev_ollama-llama3.2-3b.json \
        results/dev_llama3.2-3b_2c6bccd_20261219_092547.json

Reads the two results files only. Runs written before PR #19 have no `outcome` field, so their failures are
classified here from the recorded status and error text with the same patterns the scorer uses today
(evaluation.scoring: timeout, connection or server error -> infra_failure). That retro-classification is labelled
as such: it is read off the error text, not recorded by the run. Prints a markdown table, the transition counts
and the exact McNemar test on pass/fail (the same numbers as `make drift-runs`, which writes the JSON evidence).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from evaluation.scoring import _CONNECTION, _TIMEOUT
from evaluation.shadow_report import mcnemar_exact

_TOOL_ERR = re.compile(r"^(\w+): (timeout|internal_error)\b")


def outcome(row: dict) -> tuple[str, str]:
    """(outcome, how it was obtained): recorded by the run, or retro-classified from the error text."""
    if row.get("outcome"):
        kind = (row.get("infra_error") or {}).get("kind", "")
        return row["outcome"], f"recorded{': ' + kind if kind else ''}"
    if row.get("pass"):
        return "pass", "recorded"
    text = " ".join(str(e) for e in row.get("errors") or [])
    crashed = row.get("status") == "crashed"
    tool = _TOOL_ERR.match(text)
    if crashed or tool:
        if _TIMEOUT.search(text):
            return "infra_failure", "retro: timeout"
        if _CONNECTION.search(text):
            return "infra_failure", "retro: connection/server"
        if crashed:
            return "agent_error", "retro: crash without a network error"
    return "wrong_answer", "retro"


def _rows(run: dict) -> dict[str, dict]:
    return {r["case_id"]: r for r in (run.get("cases") or run.get("rows") or [])}


def compare(before: dict, after: dict) -> dict:
    b, a = _rows(before), _rows(after)
    if set(b) != set(a):
        raise SystemExit(f"the runs cover different cases ({len(set(b) ^ set(a))} differ)")
    table, trans = [], Counter()
    for cid in sorted(b):
        ob, how_b = outcome(b[cid])
        oa, how_a = outcome(a[cid])
        trans[(ob, oa)] += 1
        table.append({"case_id": cid, "scenario": b[cid].get("scenario"), "before": ob, "before_how": how_b,
                      "before_status": b[cid].get("status"), "before_workflow": b[cid].get("workflow"),
                      "after": oa, "after_how": how_a, "after_workflow": a[cid].get("workflow")})
    only_b = sum(1 for r in table if r["before"] == "pass" and r["after"] != "pass")
    only_a = sum(1 for r in table if r["after"] == "pass" and r["before"] != "pass")
    return {"before_run": before.get("run_id"), "after_run": after.get("run_id"),
            "commits": [(before.get("git") or {}).get("commit"), (after.get("git") or {}).get("commit")],
            "n": len(table), "cases": table,
            "transitions": {f"{x} -> {y}": n for (x, y), n in sorted(trans.items())},
            "mcnemar": {"before_only_pass": only_b, "after_only_pass": only_a, "p_exact": mcnemar_exact(only_b, only_a)}}


def markdown(r: dict) -> str:
    out = [f"Before `{r['before_run']}` ({str(r['commits'][0])[:7]}) vs after `{r['after_run']}` "
           f"({str(r['commits'][1])[:7]}), {r['n']} matched cases.", "",
           "| Transition | Cases |", "| --- | --- |"]
    out += [f"| {k} | {v} |" for k, v in r["transitions"].items()]
    m = r["mcnemar"]
    out += ["", f"Exact McNemar on pass/fail: before-only passes {m['before_only_pass']}, after-only passes "
            f"{m['after_only_pass']}, two-sided p = {m['p_exact']}.", "",
            "| Case | Scenario | Before | How | Before status / workflow | After | After workflow |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for c in r["cases"]:
        out.append(f"| {c['case_id']} | {c['scenario']} | {c['before']} | {c['before_how']} | "
                   f"{c['before_status']} / {c['before_workflow'] or '-'} | {c['after']} | {c['after_workflow'] or '-'} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("before", type=Path)
    ap.add_argument("after", type=Path)
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    a = ap.parse_args(argv)
    r = compare(json.loads(a.before.read_text(encoding="utf-8")), json.loads(a.after.read_text(encoding="utf-8")))
    sys.stdout.write(json.dumps(r, indent=2) + "\n" if a.json else markdown(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
