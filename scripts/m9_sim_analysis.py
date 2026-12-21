"""M9 (C10): verify the phase 1 / phase 2 simulator files and analyse what they show.

Reads the two committed files and never changes them. Recomputes each file's summary from its session records
(`simulator.run.summarize`) and the phase 2 drift report from both files' sessions (`simulator.drift.drift_report`),
checks the session plan against `plan_sessions` for the recorded seed and phase (provenance: no hand-picked
sessions), and measures the injected tool timeouts from the error text each failed session recorded
("no answer in <N>s"), with a sensitivity check of the latency numbers without those sessions.

    python -m scripts.m9_sim_analysis
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "results" / "simulated"
TAG = "20261220_085944"
P1 = SIM / f"sim_m9_phase1_fake_seed42_{TAG}.json"
P2 = SIM / f"sim_m9_phase2_fake_seed42_{TAG}.json"
FIG = ROOT / "docs" / "experiments" / "figures"
SIM_TIMEOUTS = {"TOOL_TIMEOUT_S": 1.0, "LLM_TOOL_TIMEOUT_S": 2.0, "FAULT_TIMEOUT_EXTRA_S": 0.5}  # simulator.run.configure
TIMEOUT_RE = re.compile(r"^(\w+): timeout \(no answer in ([\d.]+)s\)")


def _close(a, b, tol: float = 1e-3) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k], tol) for k in a)
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and abs(float(a) - float(b)) <= tol
    return a == b


def plan_check(run: dict) -> dict:
    """Case, fault, shadow flag and request of every session against the deterministic plan for the recorded
    seed / phase / scenario / rates. User names carry a random run tag and are not compared."""
    from simulator.run import doc_index, load_dev_cases, plan_sessions

    plan = plan_sessions(load_dev_cases(), doc_index(), len(run["sessions"]), run["seed"], run["phase"],
                         run["scenario"], run["fault_rate"], run["shadow_rate"])
    by_n = {s["session"]: s for s in run["sessions"]}
    bad = [p.n for p in plan if (by_n[p.n]["case_id"], by_n[p.n]["fault"], "shadow" in by_n[p.n], by_n[p.n]["request"])
           != (p.case["case_id"], p.fault, p.shadow, p.request)]
    return {"sessions": len(plan), "mismatches": bad, "matches_plan": not bad}


def timeout_analysis(run: dict) -> dict:
    """Effective timeouts as recorded by the sessions themselves, and what they cost."""

    rows = [s for s in run["sessions"] if s["fault"] == "tool_timeout"]
    seen: dict[str, set] = {}
    per = []
    for s in rows:
        hits = [m.groups() for m in (TIMEOUT_RE.match(e) for e in s.get("errors", [])) if m]
        for tool, secs in hits:
            seen.setdefault(tool, set()).add(float(secs))
        per.append({"session": s["session"], "scenario": s["scenario"], "status": s["status"],
                    "outcome": s["outcome"], "latency_s": s["latency_s"],
                    "timed_out_calls": len(hits), "recorded_timeout_s": sorted({float(x) for _, x in hits})})
    total = sum(s["latency_s"] or 0 for s in run["sessions"])
    tt = sum(r["latency_s"] or 0 for r in per)
    others = [s["latency_s"] for s in run["sessions"] if s["fault"] != "tool_timeout"]
    return {
        "sessions_with_tool_timeout": len(per),
        "recorded_timeout_s_by_tool": {k: sorted(v) for k, v in seen.items()},
        "intended_simulator_timeouts": SIM_TIMEOUTS,
        "sessions": per,
        "session_seconds_total": round(total, 1),
        "session_seconds_in_tool_timeout_sessions": round(tt, 1),
        "share_of_session_seconds": round(tt / total, 4) if total else None,
        "max_latency_other_sessions_s": max(others) if others else None,
        "outcomes_of_tool_timeout_sessions": {o: sum(r["outcome"] == o for r in per) for o in sorted({r["outcome"] for r in per})},
    }


def latency_without_timeouts(p1: dict, p2: dict) -> dict:
    from simulator.drift import ks_2samp
    from simulator.run import summarize

    keep = lambda run: [s for s in run["sessions"] if s["fault"] != "tool_timeout"]  # noqa: E731
    a, b = keep(p1), keep(p2)
    s1, s2 = summarize(a), summarize(b)
    stat, p = ks_2samp([s["latency_s"] for s in a], [s["latency_s"] for s in b])
    return {"note": "sensitivity check only: the tool_timeout sessions removed from both phases",
            "n": [len(a), len(b)],
            "phase1": {"latency_p50_s": s1["latency_p50_s"], "latency_p95_s": s1["latency_p95_s"]},
            "phase2": {"latency_p50_s": s2["latency_p50_s"], "latency_p95_s": s2["latency_p95_s"]},
            "latency_ks": {"ks_stat": stat, "p_value": p, "drift": p < 0.05}}


def psi_chart(drift: dict) -> str:
    from scripts.retrieval_charts import grouped_bars

    names = {"workflow": "Workflow mix", "n_docs": "Documents per request", "chars_bucket": "Document length",
             "pages_bucket": "Page count"}
    keys = [k for k in names if k in drift["psi"]]
    vmax = max(0.6, max(drift["psi"][k]["psi"] for k in keys))
    return grouped_bars(
        "Phase 2 vs phase 1: request drift (PSI)",
        "300 simulated sessions each, fake model; above 0.2 = drift, 0.1-0.2 = moderate",
        [names[k] for k in keys], [("PSI", [drift["psi"][k]["psi"] for k in keys])],
        "Source: the phase 2 file's drift block, recomputed by python -m scripts.m9_sim_analysis",
        vmax=round(vmax + 0.05, 2), ticks=(0, 0.1, 0.2, 0.4, 0.6), fmt="{:.3f}")


def analyse(p1_path: Path, p2_path: Path, plans: bool = True) -> dict:
    from simulator.drift import drift_report
    from simulator.run import summarize

    p1, p2 = json.loads(p1_path.read_text()), json.loads(p2_path.read_text())
    files = {}
    for name, run in (("phase1", p1), ("phase2", p2)):
        rec = summarize(run["sessions"])
        files[name] = {
            "run_id": run["run_id"], "kind": run["kind"], "model": run["model"], "seed": run["seed"],
            "phase": run["phase"], "git": run["git"], "wall_time_s": run["wall_time_s"], "command": run["command"],
            "sessions": len(run["sessions"]), "unique_sessions": len({s["session"] for s in run["sessions"]}),
            "unique_traces": len({s["trace_id"] for s in run["sessions"]}),
            "summary_recomputed_equals_file": _close(rec, run["summary"]),
            "summary": rec,
            "plan": plan_check(run) if plans else None,
            "tool_timeouts": timeout_analysis(run),
        }
    drift = drift_report(p1, p2)
    stored = p2.get("drift") or {}
    return {
        "kind": "simulated",
        "note": "Fake model: checks the monitoring pipeline (traffic, faults, drift detection), never Qwen accuracy.",
        "files": files,
        "drift_recomputed_equals_file": _close({k: drift[k] for k in ("psi", "ks", "drift_detected")},
                                               {k: stored.get(k) for k in ("psi", "ks", "drift_detected")}),
        "drift": {"psi": {k: v["psi"] for k, v in drift["psi"].items()},
                  "ks": {k: {"ks_stat": v["ks_stat"], "p_value": v["p_value"]} for k, v in drift["ks"].items()},
                  "drift_detected": drift["drift_detected"]},
        "latency_without_tool_timeout_sessions": latency_without_timeouts(p1, p2),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--phase1", type=Path, default=P1)
    p.add_argument("--phase2", type=Path, default=P2)
    p.add_argument("--out", type=Path, default=ROOT / f"results/simulated/m9_analysis_{TAG}.json")
    p.add_argument("--figures", type=Path, default=FIG)
    a = p.parse_args(argv)
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: results are append-only, pass --out <new file>")
    rep = {"command": ("python -m scripts.m9_sim_analysis " + " ".join(sys.argv[1:] if argv is None else argv)).strip(),
           **analyse(a.phase1, a.phase2)}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rep, indent=2) + "\n")
    p2 = json.loads(a.phase2.read_text())
    from simulator.drift import drift_report
    (a.figures / "c10_m9_drift_psi.svg").write_text(psi_chart(drift_report(json.loads(a.phase1.read_text()), p2)))
    for k, v in rep["files"].items():
        t = v["tool_timeouts"]
        print(f"{k}: summary ok={v['summary_recomputed_equals_file']} plan ok={v['plan']['matches_plan']} "
              f"timeouts={t['recorded_timeout_s_by_tool']} share={t['share_of_session_seconds']}")
    print(f"drift ok={rep['drift_recomputed_equals_file']} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
