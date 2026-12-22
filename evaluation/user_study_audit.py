"""C3 audit evidence: verify the six Audit log exports of the user study and report only what they prove.

    python -m evaluation.user_study_audit            # verify, print, compare with the committed results file
    python -m evaluation.user_study_audit --write    # first time only: write results/c3_audit_evidence.json

The exports (evaluation/user_study/audit_exports/, unchanged, SHA256SUMS) come from the app's Audit log page. That
page records two things only: an escalation by the agent and a decision by a person. It does not record answered
questions, Manual-mode plans, tasks that failed, help from the facilitator or task start times. So this script
never derives task success, completion time, assistance or SUS from them: those come from the facilitator sheets
through evaluation.user_study. The interval it reports runs from an escalation being logged to the decision on it.
The output is deterministic (no timestamp), so the committed file can be recomputed exactly.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHEETS = ROOT / "evaluation" / "user_study" / "recording_sheets"
EXPORTS = ROOT / "evaluation" / "user_study" / "audit_exports"
OUT = ROOT / "results" / "c3_audit_evidence.json"
FIELDS = ["ID", "Time (UTC)", "Actor", "Action", "Subject / Summary", "Note / Reasons"]
SUBJECT = "INV-2041 vs PO-0815"
# The two planted differences of task 2 (docs/user_study_kit/3_facilitator_script.md)
EXPECTED = (re.compile(r"unit price 12\.50? vs 12\.00?\b"), re.compile(r"total 256\.50? vs 250\.80?\b"))
TOOL_BACKOFF_S = 1.5  # agent/mcp_client.py: 0.5 s + 1.0 s between the three attempts on a broken tool
HUMAN = re.compile(r"^human:(T\d{1,2})$")
NOT_RECORDED = ["task success as judged by the facilitator (all tasks)", "task completion times",
                "requests for help", "SUS answers", "participant background", "spoken quotes and open answers",
                "any evidence about tasks 1, 3, 4 and 5", "model, prompt version and autonomy mode of the session"]


def check_hashes(folder: Path, pattern: str = "*.csv") -> dict[str, str]:
    """File name -> SHA-256, after checking every export against SHA256SUMS."""
    want = {name: h for h, name in (x.split() for x in (folder / "SHA256SUMS").read_text().splitlines() if x.strip())}
    have = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob(pattern))}
    if have != want:
        raise SystemExit(f"files in {folder.name} differ from SHA256SUMS: {sorted(set(have.items()) ^ set(want.items()))}")
    return have


def read_export(path: Path) -> dict:
    """One participant's export, oldest event first, each decision paired with the escalation before it."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"{path.name}: unexpected columns {reader.fieldnames}")
        rows = sorted(reader, key=lambda r: int(r["ID"]))
    times = [datetime.fromisoformat(r["Time (UTC)"]) for r in rows]
    if times != sorted(times):
        raise ValueError(f"{path.name}: audit IDs and times are not in the same order")
    testers, escalations, decisions, pending = set(), [], [], None
    for r, t in zip(rows, times):
        if r["Actor"] == "agent" and r["Action"] == "escalate":
            pending = {"id": int(r["ID"]), "time": r["Time (UTC)"], "reasons": r["Note / Reasons"],
                       "both_expected_differences": all(p.search(r["Subject / Summary"]) for p in EXPECTED),
                       "identifiers_filled_by_code": "the model left it out" in r["Subject / Summary"],
                       "decision_id": None}
            escalations.append(pending)
            pending_time = t
        elif (m := HUMAN.match(r["Actor"])) and r["Action"] in ("decision.approve", "decision.reject"):
            if pending is None or r["Subject / Summary"] != SUBJECT:
                raise ValueError(f"{path.name}: decision {r['ID']} does not follow an escalation on {SUBJECT}")
            testers.add(m[1])
            pending["decision_id"] = int(r["ID"])
            decisions.append({"id": int(r["ID"]), "time": r["Time (UTC)"], "decision": r["Action"].split(".")[1],
                              "note": r["Note / Reasons"],
                              "seconds_after_escalation": round((t - pending_time).total_seconds(), 1)})
            pending = None
        else:
            raise ValueError(f"{path.name}: unexpected event {r['Actor']} {r['Action']}")
    if len(testers) != 1:
        raise ValueError(f"{path.name}: expected decisions by one tester, found {sorted(testers)}")
    return {"tester": testers.pop(), "file": path.name, "audit_ids": [int(r["ID"]) for r in rows],
            "first_event": rows[0]["Time (UTC)"], "last_event": rows[-1]["Time (UTC)"],
            "escalations": escalations, "decisions": decisions}


def _id_sequences(people: list[dict]) -> list[list[str]]:
    """Testers grouped by audit store: audit_id only grows within one database, so a drop means a new one."""
    groups: list[list[str]] = []
    last = None
    for p in sorted(people, key=lambda p: p["first_event"]):
        if last is None or p["audit_ids"][0] <= last:
            groups.append([])
        groups[-1].append(p["tester"])
        last = p["audit_ids"][-1]
    return groups


def analyse(folder: Path = EXPORTS) -> dict:
    hashes = check_hashes(folder)
    people = sorted((read_export(folder / name) for name in hashes), key=lambda p: int(p["tester"][1:]))
    if len({p["tester"] for p in people}) != len(people):
        raise ValueError("two exports belong to the same tester")
    esc = [e for p in people for e in p["escalations"]]
    dec = [d for p in people for d in p["decisions"]]
    secs = [d["seconds_after_escalation"] for d in dec]
    return {
        "kind": "human",
        "command": "python -m evaluation.user_study_audit --write",
        "note": "Audit log exports of the C3 sessions. Not a user study result: no task success, time, help or SUS.",
        "status": "partial evidence: the audit log only; recording sheets and SUS are separate evidence",
        "sha256": hashes,
        "n_participant_codes": len(people),
        "participants": people,
        "totals": {
            "escalations": len(esc),
            "escalations_with_both_expected_differences": sum(e["both_expected_differences"] for e in esc),
            "decisions": len(dec),
            "rejections": sum(d["decision"] == "reject" for d in dec),
            "approvals": sum(d["decision"] == "approve" for d in dec),
            "decisions_with_a_note": sum(bool(d["note"]) for d in dec),
            "participants_with_a_rejection": sum(any(d["decision"] == "reject" for d in p["decisions"]) for p in people),
            "escalations_without_a_recorded_decision": [f"{p['tester']} #{e['id']}" for p in people
                                                       for e in p["escalations"] if e["decision_id"] is None],
        },
        "escalation_to_decision_seconds": {
            "meaning": "from the escalation being logged to the decision being logged; NOT a task completion time",
            "n": len(secs), "median": round(statistics.median(secs), 1), "min": min(secs), "max": max(secs)},
        "audit_stores": _id_sequences(people),
        "identifiers_filled_by_code": {p["tester"]: all(e["identifiers_filled_by_code"] for e in p["escalations"])
                                       for p in people},
        "not_recorded_in_the_exports": NOT_RECORDED,
    }


def cross_check(rep: dict, sessions: list[dict]) -> list[str]:
    """Contradictions between the facilitator sheets and the audit log. They are reported, never corrected."""
    out = []
    people = {p["tester"]: p for p in rep["participants"]}
    for r in sessions:
        t, task, secs = r["tester"], r["task"], float(r["seconds"])
        if r["mode"] != "app" or t not in people:
            continue
        if task == "2":
            # Every logged decision interval is a part of some run of the check, so if even the shortest one is
            # longer than the recorded time, no choice of run makes the two agree.
            shortest = min(d["seconds_after_escalation"] for d in people[t]["decisions"])
            if secs < shortest:
                out.append(f"{t} task 2: sheet {secs:g} s, but the shortest logged escalation-to-decision interval is {shortest:g} s")
            if r["success"] == "no":
                out.append(f"{t} task 2: sheet says success = no, but the log has a rejection of the faulty invoice on the approval card")
        if task == "5" and secs < TOOL_BACKOFF_S:
            out.append(f"{t} task 5: sheet {secs:g} s, but the app waits {TOOL_BACKOFF_S:g} s between its three attempts before it shows the failure")
        if task == "5" and r["success"] == "yes" and r["asked_help"] == "yes":
            out.append(f"{t} task 5: success = yes with help = yes, but the protocol's \"yes\" is without help")
    return out


def markdown(rep: dict) -> str:
    lines = ["| Tester | Audit IDs | First to last event (UTC) | Escalations | Decisions | Seconds from escalation to decision | Notes typed |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for p in rep["participants"]:
        d = p["decisions"]
        notes = "; ".join(f'"{x["note"]}"' for x in d if x["note"]) or "none"
        lines.append(f"| {p['tester']} | {p['audit_ids'][0]}-{p['audit_ids'][-1]} | {p['first_event'][11:19]} to {p['last_event'][11:19]} "
                     f"| {len(p['escalations'])} | {len(d)} {'/'.join(sorted({x['decision'] for x in d}))} "
                     f"| {', '.join(str(x['seconds_after_escalation']) for x in d)} | {notes} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="C3: verify the audit exports and report only what they prove")
    p.add_argument("--write", action="store_true", help=f"write {OUT.name} (refuses to overwrite)")
    a = p.parse_args(argv)
    rep = analyse()
    print(markdown(rep))
    print(json.dumps({k: rep[k] for k in ("totals", "escalation_to_decision_seconds", "audit_stores")}, indent=2))
    check_hashes(SHEETS, "*.pdf")
    from evaluation.user_study import STUDY_DIR, _read

    print("Sheets against the audit log:")
    print("\n".join(f"  {x}" for x in cross_check(rep, _read(STUDY_DIR / "sessions.csv"))) or "  no contradiction")
    if a.write:
        from evaluation.run_eval import refuse_overwrite

        refuse_overwrite(OUT, False, "The exports are fixed; run without --write to check it.")
        OUT.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"-> {OUT.relative_to(ROOT)}")
    elif OUT.exists():
        same = json.loads(OUT.read_text(encoding="utf-8")) == rep
        print(f"{OUT.relative_to(ROOT)} {'matches' if same else 'DOES NOT match'} the exports")
        return 0 if same else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
