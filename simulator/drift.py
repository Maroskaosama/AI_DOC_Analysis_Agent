"""Drift test (C10): PSI on request features and a two-sample KS test on latency and confidence,
reference traffic (phase 1) vs current traffic (phase 2).

    python -m simulator.drift --reference results/simulated/sim_normal_phase1_fake_seed42.json \
                              --current   results/simulated/sim_normal_phase2_fake_seed42.json

PSI = sum((cur% - ref%) * ln(cur% / ref%)) over bins; PSI > 0.2 counts as drift (0.1-0.2 moderate).
KS: largest gap between the two empirical CDFs, with the asymptotic p-value; p < 0.05 counts as drift.
Pure Python, no SciPy.
"""
from __future__ import annotations

import argparse
import sys
import json
import math
from pathlib import Path

PSI_DRIFT = 0.2
PSI_MODERATE = 0.1
KS_ALPHA = 0.05
EPS = 1e-4  # empty bins get this share so the log stays finite

PAGE_BINS = (1, 2, 3, 5)               # pages per request: 1, 2, 3, 4-5, 6+
CHAR_BINS = (1000, 2000, 4000, 8000)   # characters of parsed text per request


def _bucket(v: float, edges: tuple) -> str:
    for e in edges:
        if v <= e:
            return f"<={e}"
    return f">{edges[-1]}"


def features(session: dict) -> dict[str, str]:
    """Categorical request features (known before the answer): what PSI compares."""
    return {
        "workflow": str(session.get("scenario")),
        "n_docs": str(min(int(session.get("n_docs", 0)), 3)),
        "pages_bucket": _bucket(session.get("pages", 0), PAGE_BINS),
        "chars_bucket": _bucket(session.get("chars", 0), CHAR_BINS),
    }


def psi(reference: list[str], current: list[str]) -> tuple[float, dict]:
    cats = sorted(set(reference) | set(current))
    out, total = {}, 0.0
    for c in cats:
        r = max(reference.count(c) / len(reference), EPS) if reference else EPS
        q = max(current.count(c) / len(current), EPS) if current else EPS
        term = (q - r) * math.log(q / r)
        total += term
        out[c] = {"reference": round(r, 4), "current": round(q, 4), "psi_term": round(term, 4)}
    return round(total, 4), out


def ks_2samp(a: list[float], b: list[float]) -> tuple[float, float]:
    """Two-sample Kolmogorov-Smirnov statistic and asymptotic two-sided p-value."""
    if not a or not b:
        return 0.0, 1.0
    a, b = sorted(a), sorted(b)
    i = j = 0
    d = 0.0
    while i < len(a) and j < len(b):
        x = min(a[i], b[j])
        while i < len(a) and a[i] <= x:
            i += 1
        while j < len(b) and b[j] <= x:
            j += 1
        d = max(d, abs(i / len(a) - j / len(b)))
    n = len(a) * len(b) / (len(a) + len(b))
    lam = (math.sqrt(n) + 0.12 + 0.11 / math.sqrt(n)) * d
    if lam < 0.3:  # the series does not converge near 0; the true p-value there is ~1
        return round(d, 4), 1.0
    p = 2 * sum((-1) ** (k - 1) * math.exp(-2 * k * k * lam * lam) for k in range(1, 101))
    return round(d, 4), round(min(max(p, 0.0), 1.0), 6)


def drift_report(reference: dict, current: dict) -> dict:
    ref, cur = reference["sessions"], current["sessions"]
    rf, cf = [features(s) for s in ref], [features(s) for s in cur]
    psis = {}
    for name in rf[0] if rf else []:
        value, bins = psi([f[name] for f in rf], [f[name] for f in cf])
        psis[name] = {"psi": value, "drift": value > PSI_DRIFT,
                      "level": "drift" if value > PSI_DRIFT else "moderate" if value > PSI_MODERATE else "stable",
                      "bins": bins}
    ks = {}
    for name in ("latency_s", "confidence", "tokens"):
        stat, p = ks_2samp([float(s[name]) for s in ref if s.get(name) is not None],
                           [float(s[name]) for s in cur if s.get(name) is not None])
        ks[name] = {"ks_stat": stat, "p_value": p, "drift": p < KS_ALPHA}
    return {
        "kind": "simulated",
        "note": f"Reference = {reference['run_id']}, current = {current['run_id']}. Model {current.get('model')}: "
                + ("simulated traffic on the fake model; request-feature PSI is meaningful as a pipeline check, "
                   "latency/confidence KS reflects the fake model only." if current.get("model") == "fake" else
                   "simulated traffic."),
        "reference_run": reference["run_id"], "current_run": current["run_id"],
        "n_reference": len(ref), "n_current": len(cur),
        "thresholds": {"psi_drift": PSI_DRIFT, "psi_moderate": PSI_MODERATE, "ks_alpha": KS_ALPHA},
        "psi": psis, "ks": ks,
        "drift_detected": any(v["drift"] for v in psis.values()) or any(v["drift"] for v in ks.values()),
    }


def push_gauges(report: dict) -> None:
    """Export the PSI and KS values as gauges so the Experiments dashboard shows them."""
    from common.telemetry import drift_ks, drift_psi

    for name, v in report["psi"].items():
        drift_psi.set(v["psi"], {"feature": name})
    for name, v in report["ks"].items():
        drift_ks.set(v["ks_stat"], {"feature": name})


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="PSI / KS drift between two simulator runs")
    p.add_argument("--reference", type=Path, required=True)
    p.add_argument("--current", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True, help="a new file: earlier drift reports are never replaced")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--push", action="store_true", help="also export the gauges over OTLP")
    a = p.parse_args(argv)
    from evaluation.run_eval import refuse_overwrite

    refuse_overwrite(a.out, a.overwrite)
    ref, cur = json.loads(a.reference.read_text()), json.loads(a.current.read_text())
    if ref.get("model") != cur.get("model"):
        raise SystemExit(f"reference ({ref.get('model')}) and current ({cur.get('model')}) use different models; "
                         "drift between them would measure the model change, not the traffic")
    report = drift_report(ref, cur)
    report["command"] = "python -m simulator.drift " + " ".join(x for x in (argv if argv is not None else sys.argv[1:])
                                                                if x not in ("--overwrite", "--push"))
    report["reference"], report["current"] = str(a.reference), str(a.current)
    report["kind"] = "simulated" if ref.get("model") == "fake" else "experiment"
    report["model"] = ref.get("model")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, indent=2) + "\n")
    if a.push:
        from common.telemetry import setup_telemetry, shutdown_telemetry

        setup_telemetry("aidoc-simulator")
        push_gauges(report)
        shutdown_telemetry()
    for name, v in report["psi"].items():
        print(f"PSI {name:13} {v['psi']:.3f}  {v['level']}")
    for name, v in report["ks"].items():
        print(f"KS  {name:13} D={v['ks_stat']:.3f} p={v['p_value']:.4f} {'drift' if v['drift'] else 'stable'}")
    print(f"drift report -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
