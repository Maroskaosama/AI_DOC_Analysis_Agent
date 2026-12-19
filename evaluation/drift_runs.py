"""Drift between two evaluation runs (Phase 4, C10 drift test; input to the root cause analyses, C11).

    python -m evaluation.drift_runs results/<reference run>.json results/<current run>.json

Phase 3's simulator/drift.py compares simulated *traffic* (request mix, latency, confidence). This compares two
*eval runs on the same cases*, which is how a change in the model, the machine or the code shows up as a
behaviour shift before the pass rate says why:

  PSI (categorical, per case): outcome (pass / wrong_answer / infra_failure / agent_error), final status,
       workflow chosen, plan source (model vs template), infrastructure failure kind
  KS  (numeric, per case): latency, tokens used, tool calls

PSI > 0.2 = drift, 0.1-0.2 moderate; KS p < 0.05 = the distributions differ. Same thresholds as Phase 3.
A paired view lists the cases whose outcome changed, and the exact McNemar test on pass/fail of the cases both
runs share (b = passed only in the reference, c = passed only in the current run). The script refuses runs on different case lists unless
--allow-different-cases, because otherwise the "drift" is just a different sample.

Writes results/drift_runs_<ref>_vs_<cur>.json (append-only; under results/simulated/ when both runs are fake).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evaluation.shadow_report import mcnemar_exact
from simulator.drift import KS_ALPHA, PSI_DRIFT, PSI_MODERATE, ks_2samp, psi

ROOT = Path(__file__).resolve().parent.parent
CATEGORICAL = ("outcome", "status", "workflow", "plan_source", "infra_kind")
NUMERIC = ("latency_s", "tokens_used", "tool_calls")


def _rows(run: dict) -> list[dict]:
    return run.get("cases") or run.get("rows") or []


def _outcome(r: dict) -> str:
    if r.get("outcome"):
        return r["outcome"]
    return "pass" if r.get("pass") else "wrong_answer"


def case_features(r: dict) -> dict:
    infra = r.get("infra_error") or {}
    tc = r.get("tool_calls")
    return {"outcome": _outcome(r), "status": str(r.get("status")), "workflow": str(r.get("workflow")),
            "plan_source": str(r.get("plan_source")), "infra_kind": str(infra.get("kind") or "none"),
            "latency_s": r.get("latency_s"), "tokens_used": r.get("tokens_used"),
            "tool_calls": len(tc) if isinstance(tc, list) else tc}


def report(ref: dict, cur: dict, allow_different: bool = False) -> dict:
    rr, cr = _rows(ref), _rows(cur)
    ids_r, ids_c = {r["case_id"] for r in rr}, {r["case_id"] for r in cr}
    if ids_r != ids_c and not allow_different:
        raise SystemExit(f"the runs cover different cases ({len(ids_r ^ ids_c)} differ); "
                         "use --allow-different-cases only if that is intended")
    fr, fc = [case_features(r) for r in rr], [case_features(r) for r in cr]
    out_psi = {}
    for name in CATEGORICAL:
        value, bins = psi([f[name] for f in fr], [f[name] for f in fc])
        out_psi[name] = {"psi": value, "drift": value > PSI_DRIFT,
                         "level": "drift" if value > PSI_DRIFT else "moderate" if value > PSI_MODERATE else "stable",
                         "bins": bins}
    out_ks = {}
    for name in NUMERIC:
        a = [float(f[name]) for f in fr if f[name] is not None]
        b = [float(f[name]) for f in fc if f[name] is not None]
        stat, p = ks_2samp(a, b)
        med = lambda xs: sorted(xs)[len(xs) // 2] if xs else None
        out_ks[name] = {"ks_stat": stat, "p_value": p, "drift": p < KS_ALPHA, "median_reference": med(a),
                        "median_current": med(b), "n": [len(a), len(b)]}
    by_r = {r["case_id"]: _outcome(r) for r in rr}
    changed = [{"case_id": r["case_id"], "reference": by_r[r["case_id"]], "current": _outcome(r)}
               for r in cr if r["case_id"] in by_r and by_r[r["case_id"]] != _outcome(r)]
    pass_r = {r["case_id"]: bool(r.get("pass")) for r in rr}
    pairs = [(pass_r[r["case_id"]], bool(r.get("pass"))) for r in cr if r["case_id"] in pass_r]
    b = sum(1 for x, y in pairs if x and not y)
    c = sum(1 for x, y in pairs if y and not x)
    paired = {"n_matched": len(pairs), "both_pass": sum(1 for x, y in pairs if x and y),
              "reference_only_pass": b, "current_only_pass": c, "both_fail": sum(1 for x, y in pairs if not x and not y),
              "mcnemar_exact_p": mcnemar_exact(b, c)}
    both_fake = ref.get("model") == "fake" and cur.get("model") == "fake"
    return {"kind": "simulated" if both_fake else "real",
            "reference_run": ref.get("run_id"), "current_run": cur.get("run_id"),
            "model": cur.get("model"), "models": [ref.get("model"), cur.get("model")],
            "commits": [(ref.get("git") or {}).get("commit"), (cur.get("git") or {}).get("commit")],
            "n_cases": [len(rr), len(cr)],
            "pass_rate": [(ref.get("summary") or {}).get("pass_rate"), (cur.get("summary") or {}).get("pass_rate")],
            "thresholds": {"psi_drift": PSI_DRIFT, "psi_moderate": PSI_MODERATE, "ks_alpha": KS_ALPHA},
            "psi": out_psi, "ks": out_ks, "changed_cases": changed, "paired_pass": paired,
            "drift_detected": any(v["drift"] for v in out_psi.values()) or any(v["drift"] for v in out_ks.values())}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="PSI/KS drift between two eval runs")
    p.add_argument("reference", type=Path)
    p.add_argument("current", type=Path)
    p.add_argument("--allow-different-cases", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    ref, cur = json.loads(a.reference.read_text()), json.loads(a.current.read_text())
    r = {"command": "python -m evaluation.drift_runs " + " ".join(sys.argv[1:] if argv is None else argv),
         **report(ref, cur, a.allow_different_cases)}
    folder = ROOT / "results" / ("simulated" if r["kind"] == "simulated" else "")
    out = a.out or folder / f"drift_runs_{a.reference.stem}_vs_{a.current.stem}.json"
    if out.exists():
        raise SystemExit(f"{out} already exists; results are never overwritten")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, indent=2) + "\n")
    print(f"drift {'DETECTED' if r['drift_detected'] else 'not detected'}: {r['reference_run']} -> {r['current_run']}")
    for k, v in r["psi"].items():
        print(f"  PSI {k:12} {v['psi']:7.3f}  {v['level']}")
    for k, v in r["ks"].items():
        print(f"  KS  {k:12} D={v['ks_stat']:.3f} p={v['p_value']:.4f}  median {v['median_reference']} -> {v['median_current']}")
    print(f"  {len(r['changed_cases'])} case(s) changed outcome")
    pp = r["paired_pass"]
    print(f"  paired pass/fail on {pp['n_matched']} matched cases: reference-only {pp['reference_only_pass']}, "
          f"current-only {pp['current_only_pass']}, exact McNemar p={pp['mcnemar_exact_p']}")
    print(f"results -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
