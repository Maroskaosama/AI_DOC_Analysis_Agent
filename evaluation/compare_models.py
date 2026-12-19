"""Model A vs B on the dev set (C2, task B7): quality, latency and cost per task from our own eval.

    make compare-models MODELS="ollama/qwen2.5:3b ollama/llama3.2:3b"          # runs make eval per model
    python -m evaluation.compare_models --models ollama/qwen2.5:3b,ollama/llama3.2:3b [--cases DOC_001,...]
    python -m evaluation.compare_models --from results/a.json results/b.json   # table from finished runs

Every model runs the same cases through evaluation.run_eval (same seed, same prompts, same code), each in
its own process, and writes its usual results/<run_id>.json. This script then puts the summaries side by
side in results/model_comparison.json and prints a markdown table. A run that used different cases, prompt
version or seed than the first one is refused, so the table only ever compares like with like.
Cost per task: the models run locally in Ollama, so the API cost is $0; latency and tokens are the cost.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
METRICS = ("pass_rate", "task_success", "routing_accuracy", "tool_recall", "tool_precision", "param_accuracy",
           "escalation_accuracy", "hallucination_rate", "latency_p50_s", "latency_p95_s", "tokens_mean",
           "cost_usd_mean", "infra_failure_rate", "pass_rate_when_infra_ok", "requirement_coverage")


def slug(model: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-")


def eval_cmd(run_id: str, out: Path, args: list[str]) -> list[str]:
    """run_eval command for a fixed run id; continues the run's checkpoint when an earlier attempt stopped."""
    from evaluation.run_eval import checkpoint_path

    if checkpoint_path(out, run_id).exists():
        print(f"checkpoint found for {run_id}: resuming it", file=sys.stderr)
        return [sys.executable, "-m", "evaluation.run_eval", "--resume", run_id, "--out", str(out), "--quiet"]
    return [sys.executable, "-m", "evaluation.run_eval", *args, "--run-id", run_id, "--out", str(out), "--quiet"]


def run_eval_or_exit(cmd: list[str], **kw) -> None:
    print("$ " + " ".join(cmd[1:]), file=sys.stderr, flush=True)
    rc = subprocess.run(cmd, cwd=ROOT, **kw).returncode
    if rc not in (0, 1):   # 1 = gate failed, not used here; 2 = model not ready; 3 = stopped; 130 = interrupted
        raise SystemExit(f"run_eval stopped (exit {rc}); finished cases are checkpointed, run the same command "
                         f"again to resume")


def run_model(model: str, split: str, seed: int, cases: str, runs: int, out: Path, tag: str = "") -> Path:
    """One model's eval at the current commit. The run id carries the commit (and an optional tag), so a later
    commit never overwrites it; a finished run at this commit is reused, an unfinished one is resumed."""
    from evaluation.run_eval import short_commit

    run_id = f"models_{split}_{slug(model)}_{short_commit()}" + (f"_{slug(tag)}" if tag else "")
    done = out / f"{run_id}.json"
    if done.exists():
        print(f"{done.name} already finished at this commit: reusing it (use --tag to run again)", file=sys.stderr)
        return done
    args = ["--split", split, "--model", model, "--seed", str(seed), "--runs", str(runs)]
    if cases:
        args += ["--cases", cases]
    run_eval_or_exit(eval_cmd(run_id, out, args))
    return done


def _case_ids(r: dict) -> list[str]:
    return sorted({c["case_id"] for c in r["cases"]})


def compare(paths: list[Path], allow_mixed_commits: bool = False) -> dict:
    runs = [json.loads(p.read_text()) for p in paths]
    first = runs[0]
    for p, r in zip(paths, runs):
        for key in ("split", "seed", "prompt_version"):
            if r[key] != first[key]:
                raise SystemExit(f"{p.name}: {key}={r[key]!r} but {paths[0].name} has {first[key]!r}")
        commit, first_commit = (r.get("git") or {}).get("commit"), (first.get("git") or {}).get("commit")
        if commit != first_commit and not allow_mixed_commits:
            raise SystemExit(f"{p.name} ran at commit {commit} but {paths[0].name} at {first_commit}: a fair "
                             f"comparison uses the same code (pass --allow-mixed-commits to compare anyway)")
        if (r.get("git") or {}).get("dirty") and not allow_mixed_commits:
            raise SystemExit(f"{p.name} ran with uncommitted changes in agent/, mcp_server/, common/ or evaluation/; "
                             f"commit them and rerun (or pass --allow-mixed-commits)")
        if _case_ids(r) != _case_ids(first):
            raise SystemExit(f"{p.name} scored other cases than {paths[0].name}")
    models = []
    for p, r in zip(paths, runs):
        s = r["summary"]
        models.append({
            "model": r["model"], "run_id": r["run_id"], "results_file": str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p),
            "git_commit": r["git"]["commit"], "runs": r.get("runs", 1),
            **{m: s.get(m) for m in METRICS},
            "pass_all_runs": s.get("pass_all_runs"),
            "by_scenario": {k: {m: v.get(m) for m in ("n", "task_success", "tool_recall", "latency_p50_s", "tokens_mean")}
                            for k, v in s["by_scenario"].items()},
            "by_tag": {k: {m: v.get(m) for m in ("n", "task_success")} for k, v in s.get("by_tag", {}).items()},
            "plan_source": s.get("plan_source"),
        })
    return {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "split": first["split"],
            "seed": first["seed"], "prompt_version": first["prompt_version"], "n_cases": len(_case_ids(first)),
            "cases": _case_ids(first), "cost_note": "local Ollama models: API cost is $0; latency and tokens are the cost",
            "models": models}


def _f(v, pct: bool = False) -> str:
    if v is None:
        return "-"
    return f"{v * 100:.0f}%" if pct else (f"{v:.2f}" if isinstance(v, float) else str(v))


def markdown(cmp: dict) -> str:
    head = ["model", "pass", "task success", "tool recall", "tool precision", "param acc", "escalation acc",
            "hallucination", "p50 s", "p95 s", "tokens/task", "$/task", "infra failures"]
    pct = {"pass_rate", "task_success", "tool_recall", "tool_precision", "param_accuracy", "escalation_accuracy",
           "hallucination_rate", "infra_failure_rate"}
    keys = ["pass_rate", "task_success", "tool_recall", "tool_precision", "param_accuracy", "escalation_accuracy",
            "hallucination_rate", "latency_p50_s", "latency_p95_s", "tokens_mean", "cost_usd_mean", "infra_failure_rate"]
    out = [f"Model comparison: {cmp['n_cases']} {cmp['split']} cases, seed {cmp['seed']}, prompts {cmp['prompt_version']}", "",
           "| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    for m in cmp["models"]:
        out.append("| " + " | ".join([m["model"]] + [_f(m[k], k in pct) for k in keys]) + " |")
    scen = sorted({s for m in cmp["models"] for s in m["by_scenario"]})
    out += ["", "Task success by scenario:", "", "| model | " + " | ".join(scen) + " |", "|" + " --- |" * (len(scen) + 1)]
    for m in cmp["models"]:
        out.append("| " + m["model"] + " | " + " | ".join(_f(m["by_scenario"].get(s, {}).get("task_success"), True) for s in scen) + " |")
    if any(m.get("infra_failure_rate") for m in cmp["models"]):
        out += ["", "Infrastructure failures (timeouts, refused connections, server crashes) count as failed cases in "
                "every column above. Pass rate on the cases the server could serve, for root cause analysis only: "
                + "; ".join(f"{m['model']} {_f(m.get('pass_rate_when_infra_ok'), True)}" for m in cmp["models"])]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Compare models on the same eval cases")
    p.add_argument("--models", default="", help="comma-separated LiteLLM model ids")
    p.add_argument("--from", dest="from_files", nargs="+", type=Path, help="finished results files instead of running")
    p.add_argument("--split", default="dev")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--cases", default="", help="comma-separated case ids (default: all cases of the split)")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--tag", default="", help="label for a deliberate second run at the same commit")
    p.add_argument("--out", type=Path, default=None, help="default: results/model_comparison_<split>_<commit>.json")
    p.add_argument("--overwrite", action="store_true", help="allow replacing an existing comparison file")
    p.add_argument("--allow-mixed-commits", action="store_true", help="compare runs made at different commits")
    a = p.parse_args(argv)
    from evaluation.run_eval import refuse_overwrite, short_commit

    a.out = a.out or RESULTS / (f"model_comparison_{a.split}_{short_commit()}" + (f"_{slug(a.tag)}" if a.tag else "") + ".json")
    refuse_overwrite(a.out, a.overwrite)
    if a.from_files:
        paths = a.from_files
    else:
        models = [m.strip() for m in re.split(r"[,\s]+", a.models) if m.strip()]
        if len(models) < 2:
            p.error("give at least two models (--models a,b) or --from files")
        paths = [run_model(m, a.split, a.seed, a.cases, a.runs, a.out.parent, a.tag) for m in models]
    cmp = compare(paths, a.allow_mixed_commits)
    cmp["command"] = "python -m evaluation.compare_models " + " ".join(argv if argv is not None else sys.argv[1:])
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(cmp, indent=2) + "\n")
    print(markdown(cmp))
    print(f"\nresults -> {a.out.relative_to(ROOT) if a.out.is_relative_to(ROOT) else a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
