"""C8 ablation: single planner-executor agent vs Supervisor/Extractor/Verifier on the same eval cases.

    make ablation                                    # fake model: pipeline check -> results/simulated/ablation_fake_*.json
    make ablation MODEL=ollama/qwen2.5:3b RUNS=3     # real model: the reportable result -> results/ablation_<model>_*.json

Append-only and resumable like run_eval: every finished (arm, run, case) is checkpointed to
<results>/checkpoints/<run_id>.jsonl; after a crash or Ctrl+C rerun the printed command (same arguments plus
`--run-id <id> --resume`). Infrastructure failures (model server down, timeouts) stay failed cases in every
metric and are also counted per arm under "outcomes".

Both arms run every case through the in-process MCP server with a fresh data folder per arm and run, and are
scored by the same evaluation.scoring code. Reported per arm: pass rate, task success, tool recall/precision,
parameter accuracy, escalation accuracy, tool calls, agent-side LLM calls, tokens, latency p50/p95 and failure
rate (failed, crashed or guard-stopped tasks). The delta table answers "does a second and third agent pay for
itself?"; the decision is recorded in docs/adr/0003-single-vs-multi-agent.md once the real-model run exists.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from evaluation.run_eval import DATASET, RESULTS, configure, git_info, index_files, load_cases, run_case

ARMS = ("single", "multi")


def _runner(arm: str):
    if arm == "single":
        from agent.graph import run_task

        return run_task
    from agent.multi_agent import run_multi_task

    return run_multi_task


def _pct(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return round(xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))], 3)


def arm_summary(rows: list[dict], states: list[dict]) -> dict:
    from evaluation.scoring import summarize

    s = summarize(rows)
    mean = lambda xs: round(statistics.mean(xs), 3) if xs else None  # noqa: E731
    return {
        "pass_rate": s.get("pass_rate"), "task_success": s.get("task_success"),
        "escalation_accuracy": s.get("escalation_accuracy"), "tool_recall": s.get("tool_recall"),
        "tool_precision": s.get("tool_precision"), "param_accuracy": s.get("param_accuracy"),
        "mean_tool_calls": mean([len(st.get("tool_calls", [])) for st in states]),
        "mean_llm_calls": mean([st.get("llm_calls", 0) for st in states]),
        "mean_tokens": mean([st.get("tokens_used", 0) or 0 for st in states]),
        "mean_cost_usd": mean([st.get("cost_usd", 0.0) or 0.0 for st in states]),
        "latency_p50_s": _pct([st.get("latency_s") for st in states], 0.5),
        "latency_p95_s": _pct([st.get("latency_s") for st in states], 0.95),
        "failure_rate": round(sum(st.get("status") in ("failed", "crashed", "guard_stop") for st in states) / len(states), 3)
        if states else None,
        "outcomes": {k: sum(1 for r in rows if (r.get("outcome") or ("pass" if r["pass"] else "wrong_answer")) == k)
                     for k in ("pass", "wrong_answer", "infra_failure")},
        "n": len(rows),
    }


def _slim_state(st: dict) -> dict:
    """What arm_summary needs from a state, small enough to checkpoint."""
    return {"tool_calls": [c.get("name") if isinstance(c, dict) else str(c) for c in st.get("tool_calls", [])],
            "llm_calls": st.get("llm_calls", 0), "tokens_used": st.get("tokens_used", 0) or 0,
            "cost_usd": st.get("cost_usd", 0.0) or 0.0, "latency_s": st.get("latency_s"), "status": st.get("status")}


def _run_id(args: argparse.Namespace) -> str:
    if args.run_id:
        return args.run_id
    if args.resume:
        raise SystemExit("--resume needs the --run-id printed when the run stopped")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"ablation_{args.model.replace('/', '-').replace(':', '-')}_{args.split}_seed{args.seed}_{stamp}"


async def run(args: argparse.Namespace) -> dict:
    from evaluation.checkpoint import Checkpoint, preflight, refuse_overwrite

    fake = args.model == "fake"
    run_id = _run_id(args)
    out = args.out or ((RESULTS / "simulated" if fake else RESULTS) / f"{run_id}.json")
    refuse_overwrite(out, args.overwrite, "Pass --run-id <new name>, or --overwrite on purpose.")
    cases = load_cases(args.split, args.cases.split(",") if args.cases else None)
    files = index_files(DATASET / args.split / "docs")
    configure(args.model, Path(tempfile.mkdtemp(prefix="aidoc_ablation_pre_")), "inprocess", args.prompt_version)
    preflight(args.model)
    config = {"model": args.model, "split": args.split, "runs": args.runs, "seed": args.seed, "cases": args.cases,
              "prompt_version": args.prompt_version}
    ckpt = Checkpoint(run_id, config, args.resume, folder=out.parent / "checkpoints", script="evaluation.ablation")
    out_arms, per_case = {}, {}
    started = time.perf_counter()
    for arm in ARMS:
        rows, states = [], []
        for run_no in range(1, args.runs + 1):
            todo = [c for c in cases if f"{arm}|{run_no}|{c['case_id']}" not in ckpt.done]
            tmp = Path(tempfile.mkdtemp(prefix=f"aidoc_ablation_{arm}_"))
            if todo:
                configure(args.model, tmp, "inprocess", args.prompt_version)
            for case in cases:
                key = f"{arm}|{run_no}|{case['case_id']}"
                if key in ckpt.done:
                    row, state = ckpt.done[key]["row"], ckpt.done[key]["state"]
                else:
                    try:
                        row, state = await run_case(case, files, runner=_runner(arm))
                    except BaseException:
                        print(f"\nSTOPPED at {key}; finished cases are kept. Continue with:\n  python -m evaluation.ablation "
                              f"{' '.join(a for a in sys.argv[1:] if a != '--resume')}"
                              f"{'' if args.run_id else ' --run-id ' + run_id} --resume", file=sys.stderr, flush=True)
                        raise
                    row["run"] = run_no
                    state = _slim_state(state)
                    ckpt.add(key, {"row": json.loads(json.dumps(row, default=str)), "state": state})
                rows.append(row)
                states.append(state)
                per_case.setdefault(case["case_id"], {})[f"{arm}#{run_no}"] = {
                    "pass": row["pass"], "status": state.get("status"), "tool_calls": len(state.get("tool_calls", [])),
                    "llm_calls": state.get("llm_calls", 0), "latency_s": state.get("latency_s")}
                if not args.quiet:
                    print(f"[{arm} {run_no}/{args.runs}] {case['case_id']} {'PASS' if row['pass'] else 'FAIL'}",
                          file=sys.stderr, flush=True)
            shutil.rmtree(tmp, ignore_errors=True)
        out_arms[arm] = arm_summary(rows, states)
    single, multi = out_arms["single"], out_arms["multi"]
    delta = {k: (round(multi[k] - single[k], 3) if isinstance(multi.get(k), (int, float)) and isinstance(single.get(k), (int, float))
                 else None) for k in single if k != "n"}
    from common.config import get_settings

    result = {
        "run_id": run_id, "resumed": ckpt.resumed,
        "kind": "simulated" if fake else "experiment",
        "note": ("Fake model: deterministic stand-in. Checks that both arms run and are scored identically; the "
                 "quality numbers are NOT a C8 result. Rerun with the selected Ollama model." if fake else
                 "Real-model ablation (C8)."),
        "model": args.model, "split": args.split, "runs": args.runs, "seed": args.seed,
        "prompt_version": get_settings().prompt_version, "git": git_info(), "n_cases": len(cases),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wall_time_s": round(time.perf_counter() - started, 1),
        "command": "python -m evaluation.ablation " + " ".join(a for a in sys.argv[1:] if a != "--resume"),
        "arms": out_arms, "delta_multi_minus_single": delta, "cases": per_case,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str) + "\n")
    ckpt.finish()
    shown = [k for k in single if k not in ("n", "param_accuracy", "mean_cost_usd", "outcomes")]
    print(f"{'metric':22} {'single':>10} {'multi':>10} {'delta':>10}")
    for k in shown:
        print(f"{k:22} {str(single.get(k)):>10} {str(multi.get(k)):>10} {str(delta.get(k)):>10}")
    print(f"\n{result['kind']} -> {out}")
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Single vs multi-agent ablation (C8)")
    p.add_argument("--model", default="fake")
    p.add_argument("--split", default="dev", choices=("dev",), help="dev only: held-out stays untouched until the final run")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--cases", default="")
    p.add_argument("--prompt-version", default="")
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--run-id", default="")
    p.add_argument("--resume", action="store_true", help="continue an interrupted run (same arguments + --run-id)")
    p.add_argument("--overwrite", action="store_true", help="allow replacing an existing results file")
    p.add_argument("--quiet", action="store_true")
    asyncio.run(run(p.parse_args(argv)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
