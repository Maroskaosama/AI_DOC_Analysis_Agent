"""Shadow evaluation report: is the shadow prompt better than the live one? (Phase 4, C10 shadow rollout, C11)

    python -m evaluation.shadow_report results/sim_normal_phase1_<model>_seed42.json [more simulator files]

The simulator (Phase 3) runs the shadow prompt (v2) in the background on a share of sessions and scores both
answers against ground truth; only the live prompt's (v1) answer is shown. This report turns those pairs into
a decision, with the rule fixed before the real run (so the result cannot move the goalposts):

  PROMOTE v2  if  shadow pass rate > live pass rate, the exact McNemar test on the discordant pairs gives
                  p < 0.05, and no scenario loses more than 5 points
  KEEP v1     if  v2 is not better, or a scenario regresses by more than 5 points
  NO DECISION if  fewer than 30 shadow pairs, or the difference is not significant (collect more sessions)

Also reported: the paired 2x2 table, a seeded bootstrap 95% interval for the pass-rate difference, latency of
both arms, and the same numbers on fault-free sessions only (an injected fault fails both arms alike).

Writes results/shadow_<first input stem>.json (results/simulated/ for fake-model runs; append-only).
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIN_PAIRS = 30
ALPHA = 0.05
MAX_SCENARIO_DROP = 0.05
SEED = 42


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: b = live-only passes, c = shadow-only passes."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 6)


def bootstrap_diff(pairs: list[tuple[bool, bool]], n: int = 2000, seed: int = SEED) -> tuple[float, float]:
    rng = random.Random(seed)
    diffs = []
    for _ in range(n):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        diffs.append(sum(s for _, s in sample) / len(sample) - sum(p for p, _ in sample) / len(sample))
    diffs.sort()
    return round(diffs[int(0.025 * n)], 3), round(diffs[int(0.975 * n) - 1], 3)


def _stats(sessions: list[dict]) -> dict:
    pairs = [(bool(s["pass"]), bool(s["shadow"]["pass"])) for s in sessions]
    if not pairs:
        return {"pairs": 0}
    both = sum(p and q for p, q in pairs)
    live_only = sum(p and not q for p, q in pairs)
    shadow_only = sum(q and not p for p, q in pairs)
    neither = len(pairs) - both - live_only - shadow_only
    live, shadow = (both + live_only) / len(pairs), (both + shadow_only) / len(pairs)
    lat = lambda xs: round(sorted(xs)[len(xs) // 2], 3) if xs else None
    return {"pairs": len(pairs), "live_pass_rate": round(live, 3), "shadow_pass_rate": round(shadow, 3),
            "difference": round(shadow - live, 3), "bootstrap_95ci": list(bootstrap_diff(pairs)),
            "table": {"both_pass": both, "live_only": live_only, "shadow_only": shadow_only, "neither": neither},
            "mcnemar_p": mcnemar_exact(live_only, shadow_only),
            "latency_p50_s": {"live": lat([s["latency_s"] for s in sessions if s.get("latency_s") is not None]),
                              "shadow": lat([s["shadow"]["latency_s"] for s in sessions if s["shadow"].get("latency_s") is not None])}}


def decide(overall: dict, by_scenario: dict) -> tuple[str, str]:
    if overall.get("pairs", 0) < MIN_PAIRS:
        return "no_decision", f"only {overall.get('pairs', 0)} shadow pairs (need {MIN_PAIRS})"
    drops = {k: v["difference"] for k, v in by_scenario.items() if v.get("pairs") and v["difference"] < -MAX_SCENARIO_DROP}
    if drops:
        return "keep_live", f"shadow regresses in {', '.join(f'{k} ({v:+.0%})' for k, v in drops.items())}"
    if overall["difference"] <= 0:
        return "keep_live", f"shadow is not better ({overall['difference']:+.1%})"
    if overall["mcnemar_p"] >= ALPHA:
        return "no_decision", f"shadow +{overall['difference']:.1%} but McNemar p={overall['mcnemar_p']} >= {ALPHA}"
    return "promote_shadow", f"shadow +{overall['difference']:.1%}, McNemar p={overall['mcnemar_p']}, no scenario regression"


def report(runs: list[dict]) -> dict:
    sessions = [s for r in runs for s in r["sessions"] if s.get("shadow")]
    clean = [s for s in sessions if not s.get("fault")]
    scen = sorted({s["scenario"] for s in sessions})
    by_scenario = {k: _stats([s for s in sessions if s["scenario"] == k]) for k in scen}
    overall = _stats(sessions)
    decision, why = decide(overall, by_scenario)
    models = sorted({r.get("model") for r in runs})
    fake = models == ["fake"]
    return {"kind": "simulated" if fake else "real", "runs": [r["run_id"] for r in runs],
            "model": models[0] if len(models) == 1 else ",".join(map(str, models)), "models": models,
            "seed": sorted({r.get("seed") for r in runs if r.get("seed") is not None}) or None, "bootstrap_seed": SEED,
            "live_prompt": sorted({r.get("prompt_version") for r in runs}),
            "shadow_prompt": sorted({r.get("shadow_prompt_version") for r in runs}),
            "decision_rule": {"min_pairs": MIN_PAIRS, "alpha": ALPHA, "max_scenario_drop": MAX_SCENARIO_DROP,
                              "test": "exact McNemar on discordant pairs"},
            "overall": overall, "fault_free": _stats(clean), "by_scenario": by_scenario,
            "decision": decision, "reason": why,
            "note": "fake model: checks the shadow mechanics only, not whether v2 is better" if fake else ""}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Shadow prompt evaluation from simulator results")
    p.add_argument("files", type=Path, nargs="+")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    runs = [json.loads(f.read_text()) for f in a.files]
    r = {"command": "python -m evaluation.shadow_report " + " ".join(sys.argv[1:] if argv is None else argv),
         **report(runs)}
    folder = ROOT / "results" / ("simulated" if r["kind"] == "simulated" else "")
    out = a.out or folder / f"shadow_{a.files[0].stem}.json"
    if out.exists():
        raise SystemExit(f"{out} already exists; results are never overwritten")
    out.write_text(json.dumps(r, indent=2) + "\n")
    o = r["overall"]
    if o.get("pairs"):
        print(f"{o['pairs']} pairs: live {o['live_pass_rate']:.1%} vs shadow {o['shadow_pass_rate']:.1%} "
              f"(diff {o['difference']:+.1%}, 95% CI {o['bootstrap_95ci']}, McNemar p={o['mcnemar_p']})")
    print(f"decision: {r['decision']} ({r['reason']})")
    print(f"results -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
