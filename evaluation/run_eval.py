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

Long real-model runs on a laptop (evaluation/README.md, "Running on a laptop"):
- preflight: before the first case the model server must answer and the model must load (exit 2 if not)
- checkpoint: every finished case is appended to results/checkpoints/<run_id>.jsonl (flushed to disk)
- resume: `--resume <run_id>` (or `make eval-resume RUN=<run_id>`) skips the finished cases and keeps their
  scores, so an interrupted run never starts over; the config must match the checkpoint
- recovery: after an infrastructure failure the runner waits for the server to come back; if it does not,
  or after --max-infra-streak failures in a row, it stops (exit 3) and can be resumed later
- every row has an outcome (pass / wrong_answer / infra_failure / agent_error). Infrastructure failures
  count as failed cases in every headline number; they are only reported separately.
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
DEFAULTS = {"split": "dev", "seed": 42, "runs": 1}
RESUME_KEYS = ("split", "model", "seed", "runs", "prompt_version", "mcp", "case_ids")
EXIT_GATE, EXIT_NOT_READY, EXIT_STOPPED, EXIT_INTERRUPTED = 1, 2, 3, 130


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
        from agent.llm import LLMError

        state = {"workflow": None, "status": "crashed", "errors": [f"{type(e).__name__}: {e}"[:300]],
                 "tool_calls": [], "escalation": None, "latency_s": None,
                 "infra_error": e.as_dict() if isinstance(e, LLMError) and e.infra else None}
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


def refuse_overwrite(path: Path, overwrite: bool = False, hint: str = "") -> None:
    """Experiment results are evidence: a new run never replaces an earlier file unless asked to."""
    if path.exists() and not overwrite:
        raise SystemExit(f"{path} already exists; earlier results are never overwritten. "
                         f"{hint or 'Use another --run-id / --out, or pass --overwrite on purpose.'}")


def short_commit() -> str:
    return (git_info().get("commit") or "nogit")[:7]


def checkpoint_path(out: Path, run_id: str) -> Path:
    return out / "checkpoints" / f"{run_id}.jsonl"


def append_line(path: Path, obj: dict) -> None:
    """One JSON line, flushed and fsynced, so a crash or a pulled plug loses at most the case in progress."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_checkpoint(path: Path) -> tuple[dict, list[dict]]:
    """(header, case lines). A half-written last line (the process died mid-write) is ignored."""
    lines = path.read_text(encoding="utf-8").splitlines()
    header, cases = None, []
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                break
            raise SystemExit(f"{path}: line {i + 1} is not JSON; the checkpoint is damaged")
        if obj.get("type") == "header":
            header = obj
        elif obj.get("type") == "case":
            cases.append(obj)
    if header is None:
        raise SystemExit(f"{path}: no header line; not a checkpoint written by run_eval")
    return header, cases


def resolve_args(args: argparse.Namespace) -> dict | None:
    """Fill split / model / seed / runs / cases from the checkpoint when resuming (so `--resume <run_id>`
    alone is enough), else from the defaults. Returns the checkpoint header when resuming."""
    header = None
    if args.resume:
        path = checkpoint_path(args.out, args.resume)
        if not path.exists():
            raise SystemExit(f"no checkpoint {path}; nothing to resume (finished runs delete their checkpoint)")
        header, _ = read_checkpoint(path)
        for key in ("split", "model", "seed", "runs"):
            if getattr(args, key) is None:
                setattr(args, key, header[key])
        if not args.cases and not args.limit:
            args.cases = ",".join(header["case_ids"])
        if args.cases_file is None and header.get("cases_file"):
            args.cases_file = Path(header["cases_file"])
        if not args.docs and header.get("docs"):
            args.docs = [Path(d) for d in header["docs"]]
        if not args.prompt_version and header.get("prompt_version"):
            args.prompt_version = header["prompt_version"]
    for key, default in DEFAULTS.items():
        if getattr(args, key) is None:
            setattr(args, key, default)
    if args.model is None:
        args.model = os.getenv("LLM_MODEL", "fake")
    return header


def outcome_line(summary: dict) -> str:
    o, n = summary["outcomes"], summary["n"]
    kinds = ", ".join(f"{k} {v}" for k, v in sorted(summary["infra_failures_by_kind"].items()))
    line = (f"pass {o['pass']}/{n} ({(summary['pass_rate'] or 0) * 100:.1f}%) | wrong answer {o['wrong_answer']} | "
            f"infrastructure failure {o['infra_failure']}{f' ({kinds})' if kinds else ''} | agent error {o['agent_error']}")
    if summary.get("model_errors_by_kind"):
        line += " | model errors: " + ", ".join(f"{k} {v}" for k, v in sorted(summary["model_errors_by_kind"].items()))
    if o["infra_failure"]:
        served = n - o["infra_failure"]
        diag = summary.get("pass_rate_when_infra_ok")
        line += (f"\n  diagnostic only: {diag * 100 if diag is not None else 0:.1f}% pass on the {served} case run(s) the model "
                 f"server could serve; the score stays {(summary['pass_rate'] or 0) * 100:.1f}% (infrastructure "
                 f"failures count as failed cases)")
    return line


def print_table(rows: list[dict], summary: dict, out=None) -> None:
    out = out or sys.stdout
    print(f"{'case':9} {'scenario':19} {'pass':5} {'task':5} {'esc':9} {'recall':6} {'prec':5} {'param':5} {'plan':8} "
          f"{'outcome':14} status", file=out)
    for r in rows:
        esc = f"{'Y' if r['escalation_got'] else 'N'}/{'Y' if r['escalation_expected'] else 'N'}"
        param = "-" if r["param_accuracy"] is None else f"{r['param_accuracy']:.2f}"
        infra = f" [{r['infra_error']['kind']} @ {r['infra_error']['source']}]" if r.get("infra_error") else ""
        print(f"{r['case_id']:9} {r['scenario']:19} {'PASS' if r['pass'] else 'FAIL':5} "
              f"{'ok' if r['task_success'] else 'x':5} {esc:9} {r['tool_recall']:<6.2f} {r['tool_precision']:<5.2f} "
              f"{param:5} {str(r['plan_source']):8} {r.get('outcome', '-'):14} {r['status']}{infra}", file=out)
    keys = ("pass_rate", "task_success", "routing_accuracy", "escalation_accuracy", "tool_recall", "tool_precision",
            "param_accuracy", "requirement_coverage", "latency_p50_s", "latency_p95_s")
    print("\n" + "  ".join(f"{k}={summary.get(k)}" for k in keys), file=out)
    if "outcomes" in summary:
        print(outcome_line(summary), file=out)


def _ready(wait_s: float, warm: bool):
    from agent import llm

    return llm.wait_until_ready(wait_s, warm=warm) if wait_s > 0 else llm.check_ready(warm=warm)


async def run(args: argparse.Namespace) -> dict:
    old_header = resolve_args(args)
    random.seed(args.seed)
    cases = load_cases(args.split, args.cases.split(",") if args.cases else None, args.cases_file)
    if args.limit:
        cases = cases[: args.limit]
    files = index_files(DATASET / args.split / "docs", *(args.docs or []))
    from common.config import get_settings
    from common.telemetry import setup_telemetry
    from evaluation.scoring import summarize

    setup_telemetry("aidoc-eval")
    tmp: Path | None = Path(tempfile.mkdtemp(prefix="aidoc_eval_"))
    configure(args.model, tmp, args.mcp, args.prompt_version)
    s = get_settings()
    stamp = datetime.now(timezone.utc)
    model_slug = args.model.replace("/", "-").replace(":", "-")
    run_id = args.resume or args.run_id or f"{args.split}_{model_slug}_{stamp:%Y%m%dT%H%M%SZ}"
    ckpt = checkpoint_path(args.out, run_id)
    refuse_overwrite(args.out / f"{run_id}.json", args.overwrite)
    header = {"type": "header", "run_id": run_id, "created_at": stamp.isoformat(timespec="seconds"),
              "split": args.split, "model": args.model, "seed": args.seed, "runs": args.runs,
              "prompt_version": s.prompt_version, "mcp": args.mcp, "case_ids": [c["case_id"] for c in cases],
              "cases_file": str(args.cases_file) if args.cases_file else None,
              "docs": [str(d) for d in args.docs or []], "git": git_info(),
              "llm": {"max_tokens": s.llm_max_tokens, "num_ctx": s.llm_num_ctx, "timeout_s": s.llm_timeout_s,
                      "max_retries": s.llm_max_retries},
              "command": "python -m evaluation.run_eval " + " ".join(sys.argv[1:])}
    done: dict[tuple[str, int], dict] = {}
    if old_header is not None:
        bad = [f"{k}: checkpoint {old_header.get(k)!r}, now {header[k]!r}" for k in RESUME_KEYS
               if old_header.get(k) != header[k]]
        if bad:
            raise SystemExit("cannot resume, the run config changed:\n  " + "\n  ".join(bad))
        _, lines = read_checkpoint(ckpt)
        done = {(ln["case_id"], ln["run"]): ln for ln in lines}
    elif ckpt.exists():
        raise SystemExit(f"a checkpoint for {run_id} exists ({ckpt}): continue it with --resume {run_id}, "
                         f"or delete the file to start over")

    def cleanup() -> None:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)

    def stopped(reason: str, code: int) -> dict:
        print(f"\nSTOPPED after {len(done)} of {len(cases) * args.runs} case run(s): {reason}\n"
              f"Progress is saved in {ckpt}.\nResume when the model server is stable:\n"
              f"  python -m evaluation.run_eval --resume {run_id}{' --out ' + str(args.out) if args.out != RESULTS else ''}"
              f"   (or: make eval-resume RUN={run_id})", file=sys.stderr)
        cleanup()
        return {"run_id": run_id, "stopped": reason, "exit_code": code, "checkpoint": str(ckpt), "done": len(done)}

    # Preflight before anything is written: a run that never started leaves no checkpoint behind.
    if not args.no_preflight and any((c["case_id"], r) not in done for r in range(1, args.runs + 1) for c in cases):
        ready = _ready(args.ready_wait, warm=True)
        print(f"preflight: {ready.model}: {ready.detail} ({ready.latency_s:.1f}s)", file=sys.stderr, flush=True)
        if not ready.ok:
            print(f"\nNOT STARTED: model not ready ({ready.kind}): {ready.detail}\n"
                  f"Check it with: make llm-check MODEL={args.model}", file=sys.stderr)
            cleanup()
            return {"run_id": run_id, "stopped": f"model not ready ({ready.kind}): {ready.detail}",
                    "exit_code": EXIT_NOT_READY, "done": len(done)}

    if old_header is not None:
        if old_header["git"].get("commit") != header["git"].get("commit"):
            print(f"note: code changed since the run started ({old_header['git'].get('commit')} -> "
                  f"{header['git'].get('commit')}); both commits are recorded", file=sys.stderr)
        append_line(ckpt, {"type": "resume", "at": stamp.isoformat(timespec="seconds"), "git": header["git"],
                           "done": len(done)})
        header = old_header
        print(f"resuming {run_id}: {len(done)} of {len(cases) * args.runs} case run(s) already done", file=sys.stderr)
    else:
        append_line(ckpt, header)

    streak = 0
    for run_no in range(1, args.runs + 1):
        todo = [c for c in cases if (c["case_id"], run_no) not in done]
        if not todo:
            continue
        if tmp is None:
            tmp = Path(tempfile.mkdtemp(prefix="aidoc_eval_"))
            configure(args.model, tmp, args.mcp, args.prompt_version)
        suffix = f"_{uuid.uuid4().hex[:6]}" if args.mcp == "remote" else ""
        for case in todo:
            t0 = time.perf_counter()
            row, _state = await run_case(case, files, suffix)
            row["run"] = run_no
            line = {"type": "case", "case_id": case["case_id"], "run": run_no,
                    "elapsed_s": round(time.perf_counter() - t0, 3), "row": row}
            append_line(ckpt, line)
            done[(case["case_id"], run_no)] = line
            if not args.quiet:
                err = row["infra_error"] or row.get("model_error")
                infra = f" {err['kind']} @ {err['source']}" if err else ""
                print(f"[{run_no}/{args.runs}] {case['case_id']} {'PASS' if row['pass'] else 'FAIL'} "
                      f"{row['outcome']}{infra} ({row['latency_s']}s) [{len(done)}/{len(cases) * args.runs}]",
                      file=sys.stderr, flush=True)
            if row["outcome"] != "infra_failure":
                streak = 0
                continue
            streak += 1
            if streak >= args.max_infra_streak:
                return stopped(f"{streak} infrastructure failures in a row (last: {row['infra_error']['kind']})",
                               EXIT_STOPPED)
            ready = _ready(args.recovery_wait, warm=True)
            if not ready.ok:
                return stopped(f"model server did not recover within {args.recovery_wait:.0f}s ({ready.kind}): "
                               f"{ready.detail}", EXIT_STOPPED)
        shutil.rmtree(tmp, ignore_errors=True)
        tmp = None
    cleanup()

    lines = [done[(c["case_id"], r)] for r in range(1, args.runs + 1) for c in cases]
    rows = [ln["row"] for ln in lines]
    summary = summarize(rows)
    sessions = 1 + sum(1 for ln in ckpt.read_text(encoding="utf-8").splitlines() if '"type": "resume"' in ln)
    result = {
        "run_id": run_id, "created_at": header["created_at"], "split": args.split,
        "model": args.model, "prompt_version": header["prompt_version"], "seed": args.seed, "runs": args.runs,
        "mcp": args.mcp, "git": header["git"], "n_cases": len(cases),
        "wall_time_s": round(sum(ln["elapsed_s"] for ln in lines), 1), "sessions": sessions,
        "llm": header.get("llm"), "command": header["command"],
        "summary": summary, "cases": rows,
    }
    out = args.out / f"{run_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str) + "\n")
    if not args.keep_checkpoint:
        ckpt.unlink(missing_ok=True)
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
    p.add_argument("--split", default=None, help="default: dev")
    p.add_argument("--model", default=None, help="default: LLM_MODEL or fake")
    p.add_argument("--seed", type=int, default=None, help="default: 42")
    p.add_argument("--runs", type=int, default=None, help="runs per case, default 1 (pass^k needs k > 1)")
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
    g = p.add_argument_group("long runs on local hardware")
    g.add_argument("--overwrite", action="store_true", help="allow replacing an existing results/<run_id>.json")
    g.add_argument("--check", action="store_true", help="only check that the model is ready, then exit (0 ready, 2 not)")
    g.add_argument("--resume", default="", metavar="RUN_ID",
                   help="continue an interrupted run from results/checkpoints/<RUN_ID>.jsonl (config is read from it)")
    g.add_argument("--keep-checkpoint", action="store_true", help="keep the checkpoint after the run finishes")
    g.add_argument("--no-preflight", action="store_true", help="skip the model readiness check before the first case")
    g.add_argument("--ready-wait", type=float, default=0.0,
                   help="seconds the preflight waits for the model server to come up (default: check once)")
    g.add_argument("--recovery-wait", type=float, default=120.0,
                   help="after an infrastructure failure, seconds to wait for the server before stopping")
    g.add_argument("--max-infra-streak", type=int, default=3,
                   help="stop (resumable) after this many infrastructure failures in a row")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.check:
        resolve_args(args)
        configure(args.model, Path(tempfile.mkdtemp(prefix="aidoc_check_")), args.mcp, args.prompt_version)
        from common.config import get_settings

        s = get_settings()
        print(f"model {s.llm_model} at {s.llm_api_base or 'provider default'}; max_tokens {s.llm_max_tokens}, "
              f"num_ctx {s.llm_num_ctx}, timeout {s.llm_timeout_s:.0f}s, retries {s.llm_max_retries}")
        ready = _ready(args.ready_wait, warm=True)
        print(f"{'READY' if ready.ok else 'NOT READY'}: {ready.detail} ({ready.latency_s:.1f}s)")
        return 0 if ready.ok else EXIT_NOT_READY
    try:
        result = asyncio.run(run(args))
    except KeyboardInterrupt:
        run_id = args.resume or args.run_id or "<run_id printed above>"
        print(f"\ninterrupted; finished cases are saved. Resume: python -m evaluation.run_eval --resume {run_id}",
              file=sys.stderr)
        return EXIT_INTERRUPTED
    if "stopped" in result:
        return result["exit_code"]
    return EXIT_GATE if result.get("gate", {}).get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
