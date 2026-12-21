"""Phase 5 final evaluation (C9: 5+ runs per case on the held-out split, one frozen model and prompt).

    python -m scripts.final_eval --model ollama/qwen2.5:3b                       # held-out, 5 runs, the frozen prompt
    python -m scripts.final_eval --model ollama/qwen2.5:3b --prompt-version v1   # an explicit prompt version
    python -m scripts.final_eval --model ollama/qwen2.5:3b --dry-run             # print the checks and the command
    python -m scripts.final_eval --model fake --rehearsal                        # demo rehearsal, temp folder only

Before anything runs it checks what makes the number defensible:
  1. the model is a real model (the fake model only runs with --rehearsal, into a temporary folder)
  2. the code the run depends on has no uncommitted changes (agent, mcp_server, common, evaluation, prompts)
  3. no held-out text in prompts or exemplars (evaluation.leakage)
  4. the prompt version exists
Then it runs evaluation.run_eval with a fixed run id, final_<split>_<model>_<prompt>_r<runs>_<commit>:
  - the same command again resumes an interrupted run from its checkpoint (one checkpoint per case run)
  - a run that already finished at this commit is never overwritten; the command just reports it
  - afterwards docs/results.md is regenerated (scripts.results_report)
Infrastructure failures stay failed cases in every headline metric, as in run_eval.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FROZEN_PATHS = ("agent", "mcp_server", "common", "evaluation", "document_processing")


def slug(model: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False).stdout.strip()


def run_id_for(split: str, model: str, prompt: str, runs: int, commit: str, tag: str = "") -> str:
    return f"final_{split}_{slug(model)}_{prompt}_r{runs}_{commit}" + (f"_{slug(tag)}" if tag else "")


def preflight(model: str, prompt: str, rehearsal: bool) -> list[str]:
    """Problems that make the run indefensible; empty list = go."""
    problems = []
    if model == "fake" and not rehearsal:
        problems.append("the fake model is a test stand-in: its numbers are not model performance "
                        "(use --rehearsal to try the command without writing to results/)")
    dirty = git("status", "--porcelain", "--", *FROZEN_PATHS)
    if dirty and not rehearsal:
        problems.append("uncommitted changes in code the run depends on:\n    " + dirty.replace("\n", "\n    "))
    if not (ROOT / "agent" / "prompts" / prompt).is_dir():
        problems.append(f"prompt version {prompt!r} does not exist under agent/prompts/")
    from evaluation import leakage
    hits = leakage.scan()
    if hits:
        problems.append(f"held-out text found in prompts or exemplars ({len(hits)} hits): run python -m evaluation.leakage")
    return problems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True, help="e.g. ollama/llama3.2:3b (the model chosen in the C2 comparison)")
    p.add_argument("--split", default="heldout", choices=("heldout", "dev"))
    p.add_argument("--runs", type=int, default=5, help="runs per case (C9 needs 5+)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--prompt-version", default="",
                   help="default: the frozen PROMPT_VERSION (env, else common/config.py)")
    p.add_argument("--tag", default="", help="label for a deliberate second run at the same commit")
    p.add_argument("--rehearsal", action="store_true", help="allow the fake model and a dirty tree; temp output only")
    p.add_argument("--dry-run", action="store_true", help="print the checks and the command, run nothing")
    a = p.parse_args(argv)
    if not a.prompt_version:
        from common.config import Settings
        a.prompt_version = Settings().prompt_version

    if a.runs < 5 and not a.rehearsal:
        print(f"note: --runs {a.runs} is below the 5 runs per case that C9 asks for", file=sys.stderr)
    commit = git("rev-parse", "--short", "HEAD") or "nocommit"
    out = Path(tempfile.mkdtemp(prefix="aidoc_final_rehearsal_")) if a.rehearsal else RESULTS
    run_id = run_id_for(a.split, a.model, a.prompt_version, a.runs, commit, a.tag)
    done = out / f"{run_id}.json"
    ckpt = out / "checkpoints" / f"{run_id}.jsonl"

    problems = preflight(a.model, a.prompt_version, a.rehearsal)
    for msg in problems:
        print(f"REFUSED: {msg}", file=sys.stderr)
    if problems:
        return 2

    if done.exists():
        print(f"{done.relative_to(ROOT)} already finished at commit {commit}; nothing to do "
              f"(results are append-only; use --tag for a deliberate second run)")
        return 0
    if ckpt.exists():
        cmd = [sys.executable, "-m", "evaluation.run_eval", "--resume", run_id, "--out", str(out)]
        print(f"checkpoint found: resuming {run_id}")
    else:
        cmd = [sys.executable, "-m", "evaluation.run_eval", "--split", a.split, "--model", a.model,
               "--seed", str(a.seed), "--runs", str(a.runs), "--prompt-version", a.prompt_version,
               "--run-id", run_id, "--out", str(out)]
    print("$ python " + " ".join(cmd[1:]))
    if a.dry_run:
        print(f"dry run: would write {done if a.rehearsal else done.relative_to(ROOT)}")
        return 0

    rc = subprocess.run(cmd, cwd=ROOT, check=False).returncode
    if rc not in (0, 1):
        print(f"\nrun_eval stopped (exit {rc}). Finished case runs are checkpointed: run the same "
              f"scripts.final_eval command again to resume {run_id}.", file=sys.stderr)
        return rc
    if a.rehearsal:
        print(f"rehearsal output (not evidence): {done}")
        return 0
    from scripts import results_report
    results_report.main([])
    print(f"done: {done.relative_to(ROOT)}; commit it with docs/results.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
