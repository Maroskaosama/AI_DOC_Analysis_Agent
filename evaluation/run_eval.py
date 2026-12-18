"""Run the eval cases through the real agent and write results/<run_id>.json (Phase 1 task B3).

    make eval                                   # SPLIT=dev MODEL=fake SEED=42
    make eval MODEL=ollama/qwen2.5:3b CASES=DOC_001,DOC_020
    python -m evaluation.run_eval --split dev --model fake --seed 42 [--runs 5] [--gate results/baseline.json]

Every case goes through agent.graph.run_task (classify, plan, tools over MCP, verify, escalate). By default
the MCP server runs in-process with a fresh, temporary data folder, so a run never touches demo data and two
runs with the same seed and model give the same numbers. --mcp remote uses the running MCP service instead
(inside the compose app container: DATA_DIR is the shared volume).

The results file records the git commit, prompt version, model, seed and every case's scores, so any
reported number can be traced back to one command.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evaluation" / "dataset"
RESULTS = ROOT / "results"
GATE_METRICS = ("task_success", "tool_recall")
GATE_MAX_DROP = 0.05   # 5 points


def load_cases(split: str, ids: list[str] | None = None, path: Path | None = None) -> list[dict]:
    path = path or DATASET / split / "cases.jsonl"
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if ids:
        wanted = set(ids)
        cases = [c for c in cases if c["case_id"] in wanted]
        if missing := wanted - {c["case_id"] for c in cases}:
            raise SystemExit(f"unknown case ids: {', '.join(sorted(missing))}")
    return cases


def index_files(*folders: Path) -> dict[str, Path]:
    """File name -> path for every document under the folders (names are unique per split)."""
    out: dict[str, Path] = {}
    for folder in folders:
        for p in sorted(folder.rglob("*")):
            if p.is_file() and p.suffix.lower() in (".pdf", ".docx", ".xlsx"):
                if p.name in out and out[p.name] != p:
                    raise SystemExit(f"duplicate document name {p.name}: {out[p.name]} and {p}")
                out[p.name] = p
    return out


def git_info() -> dict:
    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"commit": git("rev-parse", "HEAD") or None, "dirty": bool(git("status", "--porcelain", "--", "agent",
                                                                           "mcp_server", "common", "evaluation"))}


def configure(model: str, data_dir: Path, mcp: str, prompt_version: str | None = None) -> None:
    """Environment for the agent: model, data folder, in-process MCP, prompt version.
    Must run before the first get_settings()."""
    os.environ["LLM_MODEL"] = model
    if prompt_version:
        os.environ["PROMPT_VERSION"] = prompt_version
    if model.startswith("ollama/") and not os.getenv("LLM_API_BASE"):
        os.environ["LLM_API_BASE"] = "http://localhost:11434"   # host run against the compose ollama port
    if mcp == "inprocess":
        os.environ["DATA_DIR"] = str(data_dir)
    from common.config import get_settings

    get_settings.cache_clear()
    from agent import graph

    graph._GRAPH = None
    if mcp == "inprocess":
        from mcp_server.server import mcp as server

        graph._MCP_SERVER = server
    else:
        graph._MCP_SERVER = None


async def _parse_for(user_id: str, filename: str) -> None:
    from agent import graph
    from agent.mcp_client import call_tool

    await call_tool("parse_document", {"user_id": user_id, "filename": filename}, server=graph._MCP_SERVER)


async def run_case(case: dict, files: dict[str, Path], user_suffix: str = "", runner=None) -> tuple[dict, dict]:
    """Upload the case's documents for a fresh user, run the agent, score it. Returns (score row, state).
    `runner` defaults to agent.graph.run_task; the C8 ablation passes agent.multi_agent.run_multi_task."""
    from agent.graph import run_task

    run_task = runner or run_task
    from common.config import get_settings
    from evaluation.scoring import score_case

    up = get_settings().upload_dir
    st_in = case["state"]
    user = (st_in["user_id"] + user_suffix)[:64]
    foreign = {f for fs in (st_in.get("other_users") or {}).values() for f in fs}
    for other, names in (st_in.get("other_users") or {}).items():
        other_id = (other + user_suffix)[:64]
        for name in names:
            _copy(files, name, up / other_id)
            await _parse_for(other_id, name)
    for name in st_in["documents"]:
        if name not in foreign:
            _copy(files, name, up / user)
    request = next(m["content"] for m in reversed(case["conversation"]) if m["role"] == "user")
    try:
        state = await run_task(user, request, list(st_in["documents"]),
                               autonomy_mode=st_in.get("autonomy_mode", "agent"))
    except Exception as e:  # a crash is a failed case, not a crashed eval
        state = {"workflow": None, "status": "crashed", "errors": [f"{type(e).__name__}: {e}"[:300]],
                 "tool_calls": [], "escalation": None, "latency_s": None}
    return score_case(case, state), state


def _copy(files: dict[str, Path], name: str, folder: Path) -> None:
    if name not in files:
        raise SystemExit(f"document {name} is not in the dataset; run: python -m evaluation.generate")
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(files[name], folder / name)


def check_gate(summary: dict, baseline_path: Path, max_drop: float = GATE_MAX_DROP) -> list[str]:
    """Regressions against the baseline: a metric more than max_drop below it."""
    base = json.loads(baseline_path.read_text())["summary"]
    return [f"{m}: {summary[m]:.3f} < baseline {base[m]:.3f} - {max_drop:.2f}"
            for m in GATE_METRICS if summary.get(m) is not None and base.get(m) is not None
            and summary[m] < base[m] - max_drop]


def print_table(rows: list[dict], summary: dict, out=None) -> None:
    out = out or sys.stdout
    print(f"{'case':9} {'scenario':19} {'pass':5} {'task':5} {'esc':9} {'recall':6} {'prec':5} {'param':5} {'plan':8} status",
          file=out)
    for r in rows:
        esc = f"{'Y' if r['escalation_got'] else 'N'}/{'Y' if r['escalation_expected'] else 'N'}"
        param = "-" if r["param_accuracy"] is None else f"{r['param_accuracy']:.2f}"
        print(f"{r['case_id']:9} {r['scenario']:19} {'PASS' if r['pass'] else 'FAIL':5} "
              f"{'ok' if r['task_success'] else 'x':5} {esc:9} {r['tool_recall']:<6.2f} {r['tool_precision']:<5.2f} "
              f"{param:5} {str(r['plan_source']):8} {r['status']}", file=out)
    keys = ("pass_rate", "task_success", "routing_accuracy", "escalation_accuracy", "tool_recall", "tool_precision",
            "param_accuracy", "latency_p50_s", "latency_p95_s")
    print("\n" + "  ".join(f"{k}={summary.get(k)}" for k in keys), file=out)


async def run(args: argparse.Namespace) -> dict:
    random.seed(args.seed)
    cases = load_cases(args.split, args.cases.split(",") if args.cases else None, args.cases_file)
    if args.limit:
        cases = cases[: args.limit]
    files = index_files(DATASET / args.split / "docs", *(args.docs or []))
    from common.config import get_settings
    from common.telemetry import setup_telemetry
    from evaluation.scoring import summarize

    setup_telemetry("aidoc-eval")
    rows, states = [], {}
    started = time.perf_counter()
    for run_no in range(1, args.runs + 1):
        tmp = Path(tempfile.mkdtemp(prefix="aidoc_eval_"))
        configure(args.model, tmp, args.mcp, args.prompt_version)
        suffix = f"_{uuid.uuid4().hex[:6]}" if args.mcp == "remote" else ""
        for case in cases:
            row, state = await run_case(case, files, suffix)
            row["run"] = run_no
            rows.append(row)
            states[f"{case['case_id']}#{run_no}"] = state
            if not args.quiet:
                print(f"[{run_no}/{args.runs}] {case['case_id']} {'PASS' if row['pass'] else 'FAIL'} "
                      f"({row['latency_s']}s)", file=sys.stderr, flush=True)
        if args.mcp == "inprocess":
            shutil.rmtree(tmp, ignore_errors=True)
    summary = summarize(rows)
    s = get_settings()
    stamp = datetime.now(timezone.utc)
    model_slug = args.model.replace("/", "-").replace(":", "-")
    run_id = args.run_id or f"{args.split}_{model_slug}_{stamp:%Y%m%dT%H%M%SZ}"
    result = {
        "run_id": run_id, "created_at": stamp.isoformat(timespec="seconds"), "split": args.split,
        "model": args.model, "prompt_version": s.prompt_version, "seed": args.seed, "runs": args.runs,
        "mcp": args.mcp, "git": git_info(), "n_cases": len(cases), "wall_time_s": round(time.perf_counter() - started, 1),
        "command": "python -m evaluation.run_eval " + " ".join(sys.argv[1:]),
        "summary": summary, "cases": rows,
    }
    out = args.out / f"{run_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print_table(rows, summary)
    print(f"\nresults -> {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    if args.save_baseline:
        base = args.out / "baseline.json"
        base.write_text(json.dumps({**result, "run_id": "baseline", "source_run": run_id}, indent=2, default=str) + "\n")
        print(f"baseline -> {base}")
    if args.gate:
        problems = check_gate(summary, args.gate)
        result["gate"] = {"baseline": str(args.gate), "failed": problems}
        if problems:
            print("GATE FAILED: " + "; ".join(problems), file=sys.stderr)
    return result


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Score eval cases through the agent")
    p.add_argument("--split", default="dev")
    p.add_argument("--model", default=os.getenv("LLM_MODEL", "fake"))
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--runs", type=int, default=1, help="runs per case (pass^k needs k > 1)")
    p.add_argument("--cases", default="", help="comma-separated case ids (default: all)")
    p.add_argument("--cases-file", type=Path, default=None, help="a JSONL file of cases instead of the split's")
    p.add_argument("--docs", type=Path, action="append", help="extra folder with case documents")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--prompt-version", default="", help="prompt folder under agent/prompts (default: PROMPT_VERSION or v1)")
    p.add_argument("--mcp", choices=("inprocess", "remote"), default="inprocess")
    p.add_argument("--out", type=Path, default=RESULTS)
    p.add_argument("--run-id", default="")
    p.add_argument("--save-baseline", action="store_true", help="also write results/baseline.json")
    p.add_argument("--gate", type=Path, default=None, help="fail if task success or tool recall drops >5 points below this file")
    p.add_argument("--quiet", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    result = asyncio.run(run(args))
    return 1 if result.get("gate", {}).get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
