"""M9 (C10) alert runs, Dec 21: verify the six simulator files and the Grafana check, and summarise them.

Reads the committed files and never changes them. For each simulator file: recomputes the summary from the session
records (`simulator.run.summarize`), checks the session plan against `plan_sessions` for the recorded seed, phase,
scenario and rates (no hand-picked sessions), counts unique sessions and trace ids, reads the recorded timeouts and
git metadata as they are, and counts the timeout errors the sessions recorded. Also parses the UTF-16 Grafana check
output (panels with / without data, alert states). Fake model: monitoring pipeline only, never Qwen accuracy.

    python -m scripts.m9_alerts_analysis
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from scripts.m9_sim_analysis import TIMEOUT_RE, _close, plan_check

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "results" / "simulated"
RUNS = {  # alert scenario -> file, in the order they ran (Dec 21, UTC times in each file's created_at)
    "tool_errors": "sim_m9_tool-errors_20261221_173152.json",
    "escalation_spike_initial": "sim_m9_escalation-spike_20261221_173152.json",
    "latency": "sim_m9_latency_20261221_173152.json",
    "injection": "sim_m9_injection_20261221_173152.json",
    "escalation_baseline": "sim_m9_baseline_20261221_223506.json",
    "escalation_retry": "sim_m9_escalation-retry_20261221_223506.json",
}
GRAFANA = SIM / "grafana_check_20261221_173152.txt"
PRIOR_SESSIONS = 600  # phase 1 + phase 2 (Dec 20), verified in m9_analysis_20261220_085944.json
PANEL_RE = re.compile(r"^\s+(data|NO DATA)\s+(.+?) \[([A-Z])\]$")
ALERT_RE = re.compile(r"^\s+(firing|inactive|pending|normal)\s+(.+?) \((\S+), health (\w+)\)$")


def run_report(path: Path) -> dict:
    from simulator.run import summarize

    run = json.loads(path.read_text())
    rec = summarize(run["sessions"])
    errs = Counter()
    recorded: dict[str, set] = {}
    for s in run["sessions"]:
        for e in s.get("errors", []):
            m = TIMEOUT_RE.match(e)
            if m:
                errs[f"{m.group(1)}: timeout"] += 1
                recorded.setdefault(m.group(1), set()).add(float(m.group(2)))
            else:
                errs[e.split(" (")[0]] += 1
    return {
        "file": path.name, "run_id": run["run_id"], "kind": run["kind"], "model": run["model"], "seed": run["seed"],
        "phase": run["phase"], "scenario": run["scenario"], "fault_rate": run["fault_rate"],
        "concurrency": run.get("concurrency"), "created_at": run["created_at"], "wall_time_s": run["wall_time_s"],
        "command": run["command"], "git_as_recorded": run["git"], "timeouts_as_recorded": run.get("timeouts"),
        "sessions": len(run["sessions"]), "unique_sessions": len({s["session"] for s in run["sessions"]}),
        "unique_traces": len({s["trace_id"] for s in run["sessions"]}),
        "summary_recomputed_equals_file": _close(rec, run["summary"]),
        "summary": rec,
        "plan": plan_check(run),
        "errors_by_kind": dict(errs.most_common()),
        "recorded_timeout_s_by_tool": {k: sorted(v) for k, v in recorded.items()},
        "outcome_by_status": {f"{o}/{st}": n for (o, st), n in sorted(
            Counter((s["outcome"], s["status"]) for s in run["sessions"]).items())},
    }


def grafana_check(path: Path) -> dict:
    text = path.read_bytes().decode("utf-16")
    dash, panels, alerts = None, [], []
    for line in text.splitlines():
        if line and not line.startswith(" ") and not line.startswith("panels") and line.strip() != "Alerts":
            dash = line.strip().lstrip("\ufeff")
        m = PANEL_RE.match(line)
        if m:
            panels.append({"dashboard": dash, "panel": m.group(2), "query": m.group(3), "data": m.group(1) == "data"})
        m = ALERT_RE.match(line)
        if m:
            alerts.append({"state": m.group(1), "alert": m.group(2), "uid": m.group(3), "health": m.group(4)})
    per = {}
    for p in panels:
        d = per.setdefault(p["dashboard"], {"with_data": 0, "queries": 0})
        d["queries"] += 1
        d["with_data"] += p["data"]
    return {"file": path.name, "encoding": "utf-16", "timestamp_in_file": False,
            "queries": len(panels), "with_data": sum(p["data"] for p in panels), "by_dashboard": per,
            "no_data": [f"{p['dashboard']}: {p['panel']} [{p['query']}]" for p in panels if not p["data"]],
            "alerts": alerts}


def analyse(sim_dir: Path = SIM, grafana: Path = GRAFANA) -> dict:
    runs = {k: run_report(sim_dir / f) for k, f in RUNS.items()}
    base, retry = runs["escalation_baseline"]["summary"], runs["escalation_retry"]["summary"]
    total = sum(r["sessions"] for r in runs.values())
    return {
        "kind": "simulated",
        "note": ("Fake model: checks the monitoring pipeline (alerts, dashboards), never Qwen accuracy. The live "
                 "alert compares Prometheus rates over its own windows; the ratio below is between two files."),
        "runs": runs,
        "all_summaries_match": all(r["summary_recomputed_equals_file"] for r in runs.values()),
        "all_plans_match": all(r["plan"]["matches_plan"] for r in runs.values()),
        "sessions_today": total,
        "sessions_with_phase1_and_2": total + PRIOR_SESSIONS,
        "simulation_level_escalation_ratio_retry_vs_baseline": round(retry["escalation_rate"] / base["escalation_rate"], 3),
        "dirty_flag_by_run": {k: r["git_as_recorded"]["dirty"] for k, r in runs.items()},
        "grafana_check": grafana_check(grafana),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sim-dir", type=Path, default=SIM)
    p.add_argument("--grafana", type=Path, default=GRAFANA)
    p.add_argument("--out", type=Path, default=SIM / "m9_alerts_analysis_20261221.json")
    a = p.parse_args(argv)
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: results are append-only, pass --out <new file>")
    rep = {"command": ("python -m scripts.m9_alerts_analysis " + " ".join(sys.argv[1:] if argv is None else argv)).strip(),
           **analyse(a.sim_dir, a.grafana)}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rep, indent=2) + "\n")
    for k, r in rep["runs"].items():
        s = r["summary"]
        print(f"{k}: n={r['sessions']} summary ok={r['summary_recomputed_equals_file']} plan ok={r['plan']['matches_plan']} "
              f"esc={s['escalation_rate']} p95={s['latency_p95_s']} dirty={r['git_as_recorded']['dirty']}")
    g = rep["grafana_check"]
    print(f"grafana {g['with_data']}/{g['queries']} with data; alerts {[(x['alert'], x['state']) for x in g['alerts']]}")
    print(f"ratio {rep['simulation_level_escalation_ratio_retry_vs_baseline']} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
