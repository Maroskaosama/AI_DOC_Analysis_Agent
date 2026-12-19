"""C7 before/after on held-out: prompt v1 (no exemplars) vs v2 (exemplars + lessons from dev failures).

    make learning MODEL=ollama/qwen2.5:3b            # runs held-out twice, writes results/learning.json
    python -m evaluation.learning --model ollama/qwen2.5:3b [--runs 3]
    python -m evaluation.learning --from results/<v1 run>.json results/<v2 run>.json

Held-out is used ONLY here, to judge the change after it was made: exemplars are built from dev failures
(evaluation/exemplars.py), never from held-out, and tests/test_leakage.py checks it. Look at the held-out
summary, not at individual held-out failures, so the next round of exemplars stays blind to them.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from evaluation.compare_models import eval_cmd, run_eval_or_exit, slug

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
METRICS = ("pass_rate", "task_success", "routing_accuracy", "tool_recall", "tool_precision", "param_accuracy",
           "escalation_accuracy", "hallucination_rate", "pass_all_runs", "latency_p50_s", "tokens_mean",
           "infra_failure_rate")


def run_version(model: str, version: str, runs: int, seed: int, out: Path, tag: str = "") -> Path:
    from evaluation.run_eval import short_commit

    run_id = f"learning_heldout_{slug(model)}_{version}_{short_commit()}" + (f"_{slug(tag)}" if tag else "")
    if (out / f"{run_id}.json").exists():
        print(f"{run_id}.json already finished at this commit: reusing it (use --tag to run again)", file=sys.stderr)
        return out / f"{run_id}.json"
    cmd = eval_cmd(run_id, out, ["--split", "heldout", "--model", model, "--seed", str(seed), "--runs", str(runs),
                                 "--prompt-version", version])
    run_eval_or_exit(cmd, stdout=subprocess.DEVNULL)   # per-case held-out rows stay in the file
    return out / f"{run_id}.json"


def before_after(before: dict, after: dict) -> dict:
    for key in ("split", "model", "seed"):
        if before[key] != after[key]:
            raise SystemExit(f"before/after differ in {key}: {before[key]!r} vs {after[key]!r}")
    if before["split"] != "heldout":
        raise SystemExit("C7 before/after is reported on held-out only")
    b, a = before["summary"], after["summary"]
    rows = {m: {"before": b.get(m), "after": a.get(m),
                "delta": None if b.get(m) is None or a.get(m) is None else round(a[m] - b[m], 4)} for m in METRICS}
    scen = sorted(set(b["by_scenario"]) | set(a["by_scenario"]))
    by_scenario = {s: {"before": b["by_scenario"].get(s, {}).get("task_success"),
                       "after": a["by_scenario"].get(s, {}).get("task_success")} for s in scen}
    exemplars = ROOT / "evaluation" / "exemplars" / f"{after['prompt_version']}.json"
    meta = json.loads(exemplars.read_text()) if exemplars.exists() else {}
    return {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "split": "heldout",
            "model": before["model"], "seed": before["seed"], "runs": before.get("runs", 1), "n_cases": before["n_cases"],
            "before": {"prompt_version": before["prompt_version"], "run_id": before["run_id"], "git": before["git"]},
            "after": {"prompt_version": after["prompt_version"], "run_id": after["run_id"], "git": after["git"],
                      "exemplars_built_from": meta.get("built_from"),
                      "exemplar_sources": [e["source_case"] for e in meta.get("exemplars", [])]},
            "metrics": rows, "task_success_by_scenario": by_scenario}


def markdown(r: dict) -> str:
    out = [f"C7 held-out before/after ({r['n_cases']} cases x {r['runs']} run(s), model {r['model']}): "
           f"{r['before']['prompt_version']} -> {r['after']['prompt_version']}", "",
           "| metric | before | after | delta |", "| --- | --- | --- | --- |"]
    for m, v in r["metrics"].items():
        f = lambda x: "-" if x is None else f"{x:.3f}"  # noqa: E731
        out.append(f"| {m} | {f(v['before'])} | {f(v['after'])} | {f(v['delta'])} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Held-out before/after for prompt v2 exemplars")
    p.add_argument("--model", default="fake")
    p.add_argument("--before", default="v1")
    p.add_argument("--after", default="v2")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--from", dest="from_files", nargs=2, type=Path, help="before and after results files")
    p.add_argument("--tag", default="", help="label for a deliberate second run at the same commit")
    p.add_argument("--out", type=Path, default=None, help="default: results/learning_<model>_<before>-<after>_<commit>.json")
    p.add_argument("--overwrite", action="store_true", help="allow replacing an existing before/after file")
    a = p.parse_args(argv)
    from evaluation.run_eval import refuse_overwrite, short_commit

    out = a.out or RESULTS / (f"learning_{slug(a.model)}_{a.before}-{a.after}_{short_commit()}"
                              + (f"_{slug(a.tag)}" if a.tag else "") + ".json")
    refuse_overwrite(out, a.overwrite)
    if a.from_files:
        bp, ap = a.from_files
    else:
        bp = run_version(a.model, a.before, a.runs, a.seed, RESULTS, a.tag)
        ap = run_version(a.model, a.after, a.runs, a.seed, RESULTS, a.tag)
    r = before_after(json.loads(bp.read_text()), json.loads(ap.read_text()))
    r["command"] = "python -m evaluation.learning " + " ".join(argv if argv is not None else sys.argv[1:])
    out.write_text(json.dumps(r, indent=2) + "\n")
    print(markdown(r))
    print(f"\nresults -> {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
