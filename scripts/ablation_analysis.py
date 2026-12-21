"""C8 ablation analysis: recompute an ablation file's metrics from its per-case rows, find where the arms differ,
apply the ADR 0003 decision rule, and draw the comparison charts.

    python -m scripts.ablation_analysis results/ablation_ollama-qwen2.5-3b_v3_dev_seed42_r3_colab.json

Writes results/ablation_analysis_<run_id>.json (refuses to overwrite) and docs/experiments/figures/c8_*.svg.
Reads only the ablation file and the dev case labels (expected escalation, scenario). Deterministic.

What the per-case rows allow:
- recomputed exactly: pass rate, mean tool calls, mean agent-side LLM calls, latency p50/p95, failure rate;
- escalation accuracy: the rows keep the final status, not the escalation flag. A run whose status stays
  "not_found" or "failed" can still carry an escalation (`graph.report` only turns "answered" into "escalated"),
  so the status-based value is an upper bound and the gap to the file's value is listed;
- not recomputable (not kept per case): task success, tool recall/precision, parameter accuracy, tokens.

Attribution of an extra escalation in the multi-agent arm (by elimination on the code path, not logged):
the multi arm adds at most two model calls, the Verifier's `review` (only when there are findings) and the
Supervisor's `supervise` (always, unless the task was only planned). When the multi run made exactly one more
LLM call than the single run of the same case, `review` was skipped, so only `supervise` could add the
escalation. With two more calls, either agent could have, and the file cannot tell which.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from evaluation.ablation import _pct
from evaluation.run_eval import load_cases, refuse_overwrite
from evaluation.shadow_report import mcnemar_exact
from scripts.retrieval_charts import OUT, grouped_bars

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
ARMS = ("single", "multi")
# ADR 0003, fixed before the real run
SCENARIO_NAMES = {"invoice_comparison": "Compare", "requirement_check": "Requirements", "qa": "Q&A",
                  "extraction": "Extraction"}
RULE = {"min_gain_points": 5.0, "max_p50_ratio": 2.0}


def _runs(cases: dict, arm: str) -> list[tuple[str, int, dict]]:
    out = []
    for cid in sorted(cases):
        for key, row in cases[cid].items():
            name, _, run = key.partition("#")
            if name == arm:
                out.append((cid, int(run), row))
    return out


def recompute(cases: dict, labels: dict) -> dict:
    out = {}
    for arm in ARMS:
        rs = _runs(cases, arm)
        n = len(rs)
        out[arm] = {
            "n": n,
            "pass_rate": round(sum(r["pass"] for _, _, r in rs) / n, 4),
            "escalation_accuracy_status_based": round(
                sum((r["status"] == "escalated") == labels[c]["expected_escalation"] for c, _, r in rs) / n, 4),
            "mean_tool_calls": round(statistics.mean(r["tool_calls"] for _, _, r in rs), 3),
            "mean_llm_calls": round(statistics.mean(r["llm_calls"] for _, _, r in rs), 3),
            "latency_p50_s": _pct([r["latency_s"] for _, _, r in rs], 0.5),
            "latency_p95_s": _pct([r["latency_s"] for _, _, r in rs], 0.95),
            "failure_rate": round(sum(r["status"] in ("failed", "crashed", "guard_stop") for _, _, r in rs) / n, 3),
            "status_counts": {s: sum(r["status"] == s for _, _, r in rs)
                              for s in sorted({r["status"] for _, _, r in rs}, key=str)},
        }
    return out


def per_case(cases: dict, labels: dict) -> list[dict]:
    rows = []
    for cid in sorted(cases):
        c = cases[cid]
        runs = sorted({int(k.partition("#")[2]) for k in c})
        s = [c[f"single#{i}"] for i in runs]
        m = [c[f"multi#{i}"] for i in runs]
        sp, mp = sum(r["pass"] for r in s), sum(r["pass"] for r in m)
        if sp == mp == len(runs) and [r["status"] for r in s] == [r["status"] for r in m]:
            continue
        extra = sorted({b["llm_calls"] - a["llm_calls"] for a, b in zip(s, m)})
        lost = sp > mp
        if not lost:
            cause = None
        elif extra == [1]:
            cause = "supervisor (by elimination: one extra call, so review was skipped)"
        else:
            cause = "verifier review or supervisor (two extra calls; not logged per run)"
        rows.append({
            "case_id": cid, "scenario": labels[cid]["scenario"],
            "expected_escalation": labels[cid]["expected_escalation"],
            "single_passes": sp, "multi_passes": mp,
            "single_status": [r["status"] for r in s], "multi_status": [r["status"] for r in m],
            "extra_llm_calls": extra, "cause_of_loss": cause,
        })
    return rows


def paired(cases: dict) -> dict:
    pp = pf = fp = ff = 0
    case_s_only = case_m_only = 0
    for cid, c in cases.items():
        runs = sorted({int(k.partition("#")[2]) for k in c})
        for i in runs:
            a, b = c[f"single#{i}"]["pass"], c[f"multi#{i}"]["pass"]
            pp += a and b
            pf += a and not b
            fp += b and not a
            ff += not (a or b)
        sm = sum(c[f"single#{i}"]["pass"] for i in runs) * 2 > len(runs)
        mm = sum(c[f"multi#{i}"]["pass"] for i in runs) * 2 > len(runs)
        case_s_only += sm and not mm
        case_m_only += mm and not sm
    return {
        "runs": {"both_pass": pp, "single_only": pf, "multi_only": fp, "both_fail": ff,
                 "mcnemar_exact_p": mcnemar_exact(pf, fp),
                 "note": "3 runs of one case are not independent; the case-level test below is the conservative one"},
        "cases_majority_of_runs": {"single_only": case_s_only, "multi_only": case_m_only,
                                   "mcnemar_exact_p": mcnemar_exact(case_s_only, case_m_only)},
    }


def false_escalation_by_scenario(cases: dict, labels: dict) -> dict:
    """Share of runs of cases that expect no escalation that ended with status 'escalated'."""
    out = {}
    for arm in ARMS:
        by: dict[str, list[bool]] = {}
        for cid, _, r in _runs(cases, arm):
            if not labels[cid]["expected_escalation"]:
                by.setdefault(labels[cid]["scenario"], []).append(r["status"] == "escalated")
        out[arm] = {k: {"n": len(v), "rate": round(sum(v) / len(v), 4)} for k, v in sorted(by.items())}
    return out


def decision(arms: dict) -> dict:
    s, m = arms["single"], arms["multi"]
    gain_ts = round(100 * (m["task_success"] - s["task_success"]), 1)
    gain_esc = round(100 * (m["escalation_accuracy"] - s["escalation_accuracy"]), 1)
    ratio = round(m["latency_p50_s"] / s["latency_p50_s"], 3)
    adopt = (max(gain_ts, gain_esc) >= RULE["min_gain_points"]) and ratio <= RULE["max_p50_ratio"]
    return {"rule": "adopt multi-agent only if task success or escalation accuracy improves by >= 5 points "
                    "(mean of 3 runs) at <= 2x p50 latency (ADR 0003, fixed before the run)",
            "task_success_gain_points": gain_ts, "escalation_accuracy_gain_points": gain_esc,
            "p50_latency_ratio": ratio, "adopt_multi_agent": adopt,
            "decision": "multi-agent" if adopt else "single agent"}


def charts(d: dict, analysis: dict) -> dict[str, str]:
    s, m = d["arms"]["single"], d["arms"]["multi"]
    src = f"Source: results/{d['run_id']}.json ({d['model']}, prompt {d['prompt_version']}, dev, {d['runs']} runs x {d['n_cases']} cases per arm)."
    q = [("Pass rate", "pass_rate"), ("Task success", "task_success"), ("Escalation accuracy", "escalation_accuracy"),
         ("Tool recall", "tool_recall"), ("Tool precision", "tool_precision")]
    out = {
        "c8_quality_by_arm.svg": grouped_bars(
            "C8 ablation: single agent vs Supervisor / Extractor / Verifier",
            "Percent, mean of 3 runs on 40 dev cases; the multi-agent arm loses on escalation, tools are the same",
            [label for label, _ in q],
            [("Single agent", [round(100 * s[k], 2) for _, k in q]), ("Multi-agent", [round(100 * m[k], 2) for _, k in q])],
            src, vmax=100, ticks=(0, 25, 50, 75, 100), fmt="{:.1f}"),
    }
    ratios = [("Agent-side LLM calls", "mean_llm_calls"), ("Tokens per task", "mean_tokens"),
              ("Latency p50", "latency_p50_s"), ("Latency p95", "latency_p95_s"), ("Tool calls", "mean_tool_calls")]
    out["c8_cost_ratio.svg"] = grouped_bars(
        "C8 ablation: cost of the multi-agent arm relative to the single agent",
        "Multi-agent value divided by single-agent value (1.0 = same); ADR 0003 allows up to 2x p50 latency",
        [label for label, _ in ratios],
        [("Multi / single", [round(m[k] / s[k], 3) for _, k in ratios])], src,
        vmax=2.0, ticks=(0, 0.5, 1.0, 1.5, 2.0), fmt="{:.2f}x")
    fe = analysis["false_escalation_by_scenario"]
    scen = sorted(fe["single"])
    out["c8_false_escalations_by_scenario.svg"] = grouped_bars(
        "C8 ablation: escalations on cases that should not escalate",
        "Share of runs ending 'escalated' among cases labelled 'no escalation' (status-based, so DOC_028-030 not counted)",
        [f"{SCENARIO_NAMES.get(k, k)} ({fe['single'][k]['n']} runs)" for k in scen],
        [("Single agent", [fe["single"][k]["rate"] for k in scen]), ("Multi-agent", [fe["multi"][k]["rate"] for k in scen])],
        src)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Analyse a C8 ablation results file")
    p.add_argument("file", type=Path)
    a = p.parse_args(argv)
    d = json.loads(a.file.read_text())
    labels = {c["case_id"]: c for c in load_cases(d["split"])}
    out = RESULTS / f"ablation_analysis_{d['run_id']}.json"
    refuse_overwrite(out, False, "The analysis of this run already exists.")
    rec = recompute(d["cases"], labels)
    checks = {}
    for arm in ARMS:
        f, r = d["arms"][arm], rec[arm]
        checks[arm] = {k: {"file": f[k], "recomputed": r[k], "match": f[k] == r[k]}
                       for k in ("pass_rate", "mean_tool_calls", "mean_llm_calls", "latency_p50_s", "latency_p95_s",
                                 "failure_rate")}
        n = r["n"]
        checks[arm]["escalation_accuracy"] = {
            "file": f["escalation_accuracy"], "status_based": r["escalation_accuracy_status_based"],
            "runs_escalated_without_escalated_status": round((r["escalation_accuracy_status_based"]
                                                              - f["escalation_accuracy"]) * n)}
    analysis = {
        "kind": "analysis", "source": f"results/{a.file.name}", "run_id": d["run_id"], "model": d["model"],
        "prompt_version": d["prompt_version"], "commit": d["git"]["commit"],
        "command": "python -m scripts.ablation_analysis " + " ".join(sys.argv[1:] if argv is None else argv),
        "recomputed": rec, "checks": checks,
        "not_recomputable": ["task_success", "tool_recall", "tool_precision", "param_accuracy", "mean_tokens"],
        "paired": paired(d["cases"]),
        "cases_that_differ": per_case(d["cases"], labels),
        "false_escalation_by_scenario": false_escalation_by_scenario(d["cases"], labels),
        "adr_0003": decision(d["arms"]),
    }
    out.write_text(json.dumps(analysis, indent=2) + "\n")
    print(f"wrote {out}")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, svg in charts(d, analysis).items():
        (OUT / name).write_text(svg)
        print(f"wrote {OUT / name}")
    dec = analysis["adr_0003"]
    print(f"ADR 0003: task success {dec['task_success_gain_points']:+} pts, escalation accuracy "
          f"{dec['escalation_accuracy_gain_points']:+} pts, p50 x{dec['p50_latency_ratio']} -> {dec['decision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
