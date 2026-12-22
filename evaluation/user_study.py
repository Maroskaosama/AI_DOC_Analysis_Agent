"""C3 user study (and the C1 manual baseline) from the facilitator's sheets: validation and scoring.

The protocol is docs/user_study.md. Real people fill the sheets; nothing here simulates a tester.

    python -m evaluation.user_study template                  # creates evaluation/user_study/{sessions,sus}.csv
    # ... run the sessions, fill one row per tester x task, and one SUS row per tester ...
    python -m evaluation.user_study report                    # validates, scores -> results/user_study_<stamp>.json

sessions.csv   tester, background, mode, task, success, seconds, asked_help, found, false_alarms, quote
               mode = manual (C1 baseline by hand, docs/timing_sheet.md tasks A/B) or app (the 5 C3 tasks, 1..5)
               success = yes / partly / no (scored 1 / 0.5 / 0); found / false_alarms only for manual rows
sus.csv        tester, q1 .. q10 (1 = strongly disagree .. 5 = strongly agree)

Checks: tester codes look like T1, T2 ... (no names), quotes and notes contain no e-mail, phone or IBAN (the
report refuses until they are removed), values are in range. Two bars are reported apart and testers are never padded:
the official C3 rubric line "tested with 5+ users" (5+ testers with every app task) and the team's own protocol,
which also asks for a SUS row per tester. Completion is split into independent and with help. `--timing-unreliable
REASON` keeps the recorded seconds but reports no median. Results are append-only (a new timestamped file per
report) and marked "kind": "human".
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUDY_DIR = ROOT / "evaluation" / "user_study"
RESULTS = ROOT / "results"
MIN_TESTERS = 5
APP_TASKS = ("1", "2", "3", "4", "5")
MANUAL_TASKS = ("A", "B")
TASK_NAMES = {"1": "cited Q&A (payment date)", "2": "invoice vs PO, decide to pay (escalation/approval)",
              "3": "switch autonomy to Manual and read the plan", "4": "contract requirement (insurance)",
              "5": "graceful failure (broken search tool)",
              "A": "manual: invoice vs PO (3 differences)", "B": "manual: invoice vs delivery receipt (2 differences)"}
# docs/user_study_kit/3_facilitator_script.md: a hint makes task 3 "partly", and task 5 is "yes" only without help
NO_HELP_FOR_YES = ("3", "5")
MANUAL_KEY = {"A": 3, "B": 2}  # differences in the answer key (docs/timing_sheet.md)
SESSION_FIELDS = ["tester", "background", "mode", "task", "success", "seconds", "asked_help", "found",
                  "false_alarms", "quote"]
SUS_FIELDS = ["tester"] + [f"q{i}" for i in range(1, 11)]
SUCCESS = {"yes": 1.0, "partly": 0.5, "no": 0.0}
TESTER = re.compile(r"^T\d{1,2}$")
DATES = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4})\b")


def sus_score(answers: list[int]) -> float:
    """Brooke (1996): odd items positive, even items negative; 0..100."""
    if len(answers) != 10 or any(a not in (1, 2, 3, 4, 5) for a in answers):
        raise ValueError("SUS needs ten answers from 1 to 5")
    return 2.5 * (sum(answers[i] - 1 for i in range(0, 10, 2)) + sum(5 - answers[i] for i in range(1, 10, 2)))


def _read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:  # -sig: Excel on Windows writes a BOM
        return [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]


def _num(v: str, what: str, errors: list[str], allow_empty: bool = True) -> float | None:
    v = (v or "").strip()
    if not v:
        if not allow_empty:
            errors.append(f"{what}: missing")
        return None
    try:
        x = float(v)
    except ValueError:
        errors.append(f"{what}: {v!r} is not a number")
        return None
    if x < 0:
        errors.append(f"{what}: negative")
    return x


def validate(sessions: list[dict], sus: list[dict]) -> list[str]:
    from common.redaction import redact

    errors: list[str] = []
    seen = set()
    sessions = [{k: "" if v is None else str(v) for k, v in r.items()} for r in sessions]
    sus = [{k: "" if v is None else str(v) for k, v in r.items()} for r in sus]
    for i, r in enumerate(sessions, 2):
        where = f"sessions.csv line {i}"
        t, mode, task = (r.get("tester") or "").strip(), (r.get("mode") or "").strip().lower(), (r.get("task") or "").strip().upper()
        if not TESTER.match(t):
            errors.append(f"{where}: tester {t!r} must be a code like T1 (no names)")
        if mode not in ("app", "manual"):
            errors.append(f"{where}: mode must be app or manual")
        elif task not in (APP_TASKS if mode == "app" else MANUAL_TASKS):
            errors.append(f"{where}: task {task!r} is not a {mode} task ({', '.join(APP_TASKS if mode == 'app' else MANUAL_TASKS)})")
        if (t, mode, task) in seen:
            errors.append(f"{where}: duplicate row for {t} {mode} {task}")
        seen.add((t, mode, task))
        if mode == "app" and (r.get("success") or "").strip().lower() not in SUCCESS:
            errors.append(f"{where}: success must be yes, partly or no")
        _num(r.get("seconds", ""), f"{where} seconds", errors, allow_empty=False)
        if mode == "manual":
            found = _num(r.get("found", ""), f"{where} found", errors, allow_empty=False)
            _num(r.get("false_alarms", ""), f"{where} false_alarms", errors, allow_empty=False)
            if found is not None and task in MANUAL_KEY and found > MANUAL_KEY[task]:
                errors.append(f"{where}: found {found:g} > {MANUAL_KEY[task]} differences in the answer key")
        if (r.get("asked_help") or "").strip().lower() not in ("", "yes", "no"):
            errors.append(f"{where}: asked_help must be yes or no")
        for col in ("quote", "background"):
            text = DATES.sub("", r.get(col) or "")  # dates from the documents are not phone numbers
            if redact(text) != text:
                errors.append(f"{where}: {col} contains personal data (e-mail, phone, IBAN or card number); remove it")
    for i, r in enumerate(sus, 2):
        where = f"sus.csv line {i}"
        if not TESTER.match((r.get("tester") or "").strip()):
            errors.append(f"{where}: tester must be a code like T1")
        try:
            sus_score([int((r.get(f"q{k}") or "").strip()) for k in range(1, 11)])
        except ValueError:
            errors.append(f"{where}: q1..q10 must all be filled with 1..5")
    testers_sus = [(r.get("tester") or "").strip() for r in sus]
    for t in {x for x in testers_sus if testers_sus.count(x) > 1}:
        errors.append(f"sus.csv: {t} has more than one SUS row")
    return errors


def _median(xs: list[float]) -> float | None:
    return round(statistics.median(xs), 1) if xs else None


def _helped(r: dict) -> bool:
    return (r.get("asked_help") or "").strip().lower() == "yes"


def completion(rows: list[dict]) -> dict:
    """Completed tasks split by help, and the score when the facilitator script's no-help rule is applied."""
    done = [r for r in rows if SUCCESS[r["success"].strip().lower()] == 1.0]
    n = len(rows)
    strict = [min(SUCCESS[r["success"].strip().lower()], 0.5) if _helped(r) and r["task"].strip() in NO_HELP_FOR_YES
              else SUCCESS[r["success"].strip().lower()] for r in rows]
    return {"n": n, "completed": len(done), "independent": sum(not _helped(r) for r in done),
            "with_help": sum(_helped(r) for r in done),
            "independent_rate": round(sum(not _helped(r) for r in done) / n, 3) if n else None,
            "score_under_script_criteria": round(statistics.mean(strict), 3) if n else None}


def report(sessions: list[dict], sus: list[dict], timing_unreliable: str = "") -> dict:
    app = [r for r in sessions if r["mode"].strip().lower() == "app"]
    manual = [r for r in sessions if r["mode"].strip().lower() == "manual"]
    sus_by = {r["tester"].strip(): sus_score([int(r[f"q{k}"]) for k in range(1, 11)]) for r in sus}
    testers = sorted({r["tester"].strip() for r in sessions} | set(sus_by), key=lambda t: int(t[1:]))
    complete = [t for t in testers
                if {r["task"].strip() for r in app if r["tester"].strip() == t} >= set(APP_TASKS) and t in sus_by]
    all_tasks = [t for t in testers if {r["task"].strip() for r in app if r["tester"].strip() == t} >= set(APP_TASKS)]
    per_task = {}
    for task in APP_TASKS:
        rows = [r for r in app if r["task"].strip() == task]
        per_task[task] = {
            "name": TASK_NAMES[task], "n": len(rows),
            "success_rate": round(statistics.mean(SUCCESS[r["success"].strip().lower()] for r in rows), 3) if rows else None,
            "median_seconds": None if timing_unreliable else _median([float(r["seconds"]) for r in rows]),
            "recorded_seconds": [float(r["seconds"]) for r in rows],
            "completion": completion(rows),
            "help_rate": round(sum((r.get("asked_help") or "").strip().lower() == "yes" for r in rows) / len(rows), 3) if rows else None,
            "quotes": [r["quote"].strip() for r in rows if (r.get("quote") or "").strip()],
        }
    baseline = {}
    for task in MANUAL_TASKS:
        rows = [r for r in manual if r["task"].strip().upper() == task]
        if rows:
            baseline[task] = {
                "name": TASK_NAMES[task], "n": len(rows), "median_seconds": _median([float(r["seconds"]) for r in rows]),
                "recall": round(sum(float(r["found"]) for r in rows) / (MANUAL_KEY[task] * len(rows)), 3),
                "false_alarms_per_check": round(statistics.mean(float(r["false_alarms"]) for r in rows), 2),
            }
    sus_vals = list(sus_by.values())
    return {
        "kind": "human",
        "note": "Real testers, facilitator sheets (docs/user_study.md). Nothing simulated or imputed.",
        "testers": testers, "n_testers": len(testers), "complete_testers": complete,
        "testers_with_all_tasks": all_tasks,
        "meets_rubric_5_users": len(all_tasks) >= MIN_TESTERS,   # official C3 line; the rubric does not name SUS
        "meets_c3_min_testers": len(complete) >= MIN_TESTERS, "min_testers": MIN_TESTERS,
        "timing": {"reliable": not timing_unreliable, "reason": timing_unreliable or None},
        "sus": {"status": "collected" if sus_vals else "not collected", "per_tester": sus_by, "mean": round(statistics.mean(sus_vals), 1) if sus_vals else None,
                "sd": round(statistics.stdev(sus_vals), 1) if len(sus_vals) > 1 else None,
                "benchmark": "68 = average, 80+ = good"},
        "app_tasks": per_task,
        "completion": completion(app),
        "overall_success_rate": round(statistics.mean(SUCCESS[r["success"].strip().lower()] for r in app), 3) if app else None,
        "c1_manual_baseline": baseline,
    }


def markdown(rep: dict) -> str:
    lines = ["| Task | n | Success | Median time (s) | Asked for help |", "| --- | --- | --- | --- | --- |"]
    for k, v in rep["app_tasks"].items():
        lines.append(f"| {k}. {v['name']} | {v['n']} | {v['success_rate']} | {v['median_seconds']} | {v['help_rate']} |")
    c = rep["completion"]
    lines.append(f"\nCompleted {c['completed']}/{c['n']}: {c['independent']} independently, {c['with_help']} with help; "
                 f"score under the facilitator script's criteria {c['score_under_script_criteria']}")
    if not rep["timing"]["reliable"]:
        lines.append(f"Times not reported: {rep['timing']['reason']}")
    lines.append(f"SUS {rep['sus']['status']}: mean {rep['sus']['mean']} (sd {rep['sus']['sd']})")
    lines.append(f"Official C3 rubric, 5+ users: {len(rep['testers_with_all_tasks'])} testers with every task: "
                 f"{'met' if rep['meets_rubric_5_users'] else 'NOT met'}")
    lines.append(f"Internal protocol, tasks and SUS: {len(rep['complete_testers'])} complete of {rep['min_testers']} needed: "
                 f"{'met' if rep['meets_c3_min_testers'] else 'NOT met'}")
    for k, v in rep["c1_manual_baseline"].items():
        lines.append(f"C1 baseline {k} ({v['name']}): median {v['median_seconds']} s, recall {v['recall']}, "
                     f"false alarms {v['false_alarms_per_check']} per check (n={v['n']})")
    return "\n".join(lines)


def cmd_template(a: argparse.Namespace) -> list[Path]:
    a.dir.mkdir(parents=True, exist_ok=True)
    made = []
    for name, fields in (("sessions.csv", SESSION_FIELDS), ("sus.csv", SUS_FIELDS)):
        p = a.dir / name
        if p.exists():  # it may already hold real sessions
            print(f"{p} exists; left as it is")
            continue
        with p.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(fields)
        made.append(p)
        print(f"created {p}")
    return made


def cmd_report(a: argparse.Namespace) -> Path | None:
    from evaluation.run_eval import refuse_overwrite

    sessions, sus = _read(a.sessions), _read(a.sus)
    if not sessions and not sus:
        raise SystemExit("the sheets are empty: run the sessions first (docs/user_study.md)")
    errors = validate(sessions, sus)
    if errors:
        raise SystemExit("fix the sheets first:\n  " + "\n  ".join(errors))
    rep = report(sessions, sus, a.timing_unreliable)
    rep["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rep["model"], rep["prompt_version"] = a.model, a.prompt_version
    rep["sources"] = [str(a.sessions), str(a.sus)]
    rep["command"] = (f"python -m evaluation.user_study report --sessions {a.sessions} --sus {a.sus} "
                      f"--model {a.model} --prompt-version {a.prompt_version}"
                      + (f" --timing-unreliable \"{a.timing_unreliable}\"" if a.timing_unreliable else "")
                      + (f" --scoring-note \"{a.scoring_note}\"" if a.scoring_note else ""))
    if a.scoring_note:
        rep["scoring_note"] = a.scoring_note
    out = a.out or RESULTS / f"user_study_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    refuse_overwrite(out, False)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=2) + "\n")
    print(markdown(rep))
    print(f"\n-> {out}")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="C3 user study / C1 manual baseline: validate and score the sheets")
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("template", help="create empty sessions.csv and sus.csv (never overwrites)")
    t.add_argument("--dir", type=Path, default=STUDY_DIR)
    r = sub.add_parser("report", help="validate the sheets and write results/user_study_<stamp>.json")
    r.add_argument("--sessions", type=Path, default=STUDY_DIR / "sessions.csv")
    r.add_argument("--sus", type=Path, default=STUDY_DIR / "sus.csv")
    r.add_argument("--model", required=True, help="the model the app ran with during the sessions")
    r.add_argument("--prompt-version", default="v1")
    r.add_argument("--timing-unreliable", default="", metavar="REASON",
                   help="keep the recorded seconds but report no median, with this reason")
    r.add_argument("--scoring-note", default="", help="stored in the results file: anything that explains a score")
    r.add_argument("--out", type=Path, default=None)
    a = p.parse_args(argv)
    {"template": cmd_template, "report": cmd_report}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
