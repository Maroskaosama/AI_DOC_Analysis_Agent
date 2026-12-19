"""Checkpoint / resume and append-only output for the Phase 3 experiment scripts (simulator, ablation, judge).

Same contract as evaluation/run_eval.py (whose append_line it reuses):

- a results file that already exists is never replaced (refuse_overwrite), unless --overwrite is passed on purpose;
- every finished unit of work (a session, an ablation case, a judged sample) is appended to
  results/checkpoints/<run_id>.jsonl and fsynced, so a crash, a sleeping laptop or Ctrl+C loses at most the unit in
  progress;
- `--resume` continues from that file, refusing if the run config changed; a finished run deletes its checkpoint.
"""
from __future__ import annotations

import json
from pathlib import Path

from evaluation.run_eval import RESULTS, append_line, git_info, refuse_overwrite

__all__ = ["Checkpoint", "refuse_overwrite", "CHECKPOINTS"]

CHECKPOINTS = RESULTS / "checkpoints"


class Checkpoint:
    """One JSONL file: a header line with the run config, then one line per finished item (keyed by `key`)."""

    def __init__(self, run_id: str, config: dict, resume: bool, folder: Path = CHECKPOINTS, script: str = ""):
        self.path = folder / f"{run_id}.jsonl"
        self.done: dict[str, dict] = {}
        self.resumed = False
        if resume:
            if not self.path.exists():
                raise SystemExit(f"no checkpoint {self.path}; nothing to resume (finished runs delete their checkpoint)")
            header, items = self._read()
            changed = [f"{k}: checkpoint {header.get('config', {}).get(k)!r}, now {v!r}"
                       for k, v in config.items() if header.get("config", {}).get(k) != v]
            if changed:
                raise SystemExit("cannot resume, the run config changed:\n  " + "\n  ".join(changed))
            self.done = {it["key"]: it["data"] for it in items}
            self.resumed = True
            append_line(self.path, {"type": "resume", "git": git_info()})
        else:
            if self.path.exists():
                raise SystemExit(f"a checkpoint for {run_id} exists ({self.path}): continue it with --resume, "
                                 f"or delete the file to start over")
            append_line(self.path, {"type": "header", "run_id": run_id, "script": script, "config": config,
                                    "git": git_info()})

    def _read(self) -> tuple[dict, list[dict]]:
        lines = self.path.read_text(encoding="utf-8").splitlines()
        header, items = None, []
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                if i == len(lines) - 1:  # the process died mid-write: drop the half line
                    break
                raise SystemExit(f"{self.path}: line {i + 1} is not JSON; the checkpoint is damaged")
            if obj.get("type") == "header":
                header = obj
            elif obj.get("type") == "item":
                items.append(obj)
        if header is None:
            raise SystemExit(f"{self.path}: no header line")
        return header, items

    def add(self, key: str, data: dict) -> None:
        self.done[key] = data
        append_line(self.path, {"type": "item", "key": key, "data": data})

    def finish(self, keep: bool = False) -> None:
        if not keep:
            self.path.unlink(missing_ok=True)


def preflight(model: str) -> None:
    """Real models only: stop before anything is written if the model server is not usable (same check as
    `make llm-check`). The fake model needs no check."""
    if model == "fake":
        return
    from agent import llm

    r = llm.check_ready(warm=True)
    if not r.ok:
        raise SystemExit(f"NOT STARTED: model not ready ({r.kind}): {r.detail}\nCheck it with: make llm-check MODEL={model}")
    print(f"preflight: {r.model}: {r.detail} ({r.latency_s:.1f}s)", flush=True)
