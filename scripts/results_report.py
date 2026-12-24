"""Regenerate docs/results.md from the results files, so every number in the report traces to a file.

    python -m scripts.results_report             # write docs/results.md
    python -m scripts.results_report --check     # exit 1 if docs/results.md is out of date

Real-model results and fake-model / simulated results go in separate sections. A file counts as real only when
its model is not the fake model, so a fake-model number can never be presented as model performance. The output
is deterministic (sorted, no timestamps of its own), so it can be checked in CI.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUT = ROOT / "docs" / "results.md"

EVAL_COLS = [("pass_rate", "pass", True), ("task_success", "task success", True), ("tool_recall", "tool recall", True),
             ("tool_precision", "tool prec.", True), ("param_accuracy", "param acc.", True),
             ("escalation_accuracy", "escalation acc.", True), ("hallucination_rate", "halluc.", True),
             ("pass_all_runs", "pass^k", True), ("infra_failure_rate", "infra fail", True),
             ("latency_p50_s", "p50 s", False), ("latency_p95_s", "p95 s", False), ("tokens_mean", "tokens", False)]

# Files written before their tool stored a `command`; the command is written out in a README instead.
COMMAND_IN_README = {"results/unseen_rehearsal/unseen_*.json": ("results/README.md", "python -m evaluation.run_case")}


def _f(v, pct: bool) -> str:
    if v is None or v == "":
        return "-"
    if isinstance(v, (int, float)):
        return f"{v * 100:.1f}%" if pct else (f"{v:.2f}" if isinstance(v, float) else str(v))
    return str(v)


def _models(d: dict) -> list[str]:
    out = [d[k] for k in ("model", "judge_model") if isinstance(d.get(k), str)]
    out += [m["model"] if isinstance(m, dict) else m for m in d.get("models") or []
            if isinstance(m, (str, dict)) and (isinstance(m, str) or isinstance(m.get("model"), str))]
    return out


def _human(d: dict) -> bool:
    return d.get("kind") == "human"


def _real(d: dict) -> bool:
    if _human(d):
        return False
    ms = _models(d)
    return bool(ms) and not all(m == "fake" or m.startswith("fake") for m in ms)


def _commit(d: dict) -> str:
    g = d.get("git") or {}
    c = (g.get("commit") or "")[:7]
    return (c + ("+dirty" if g.get("dirty") else "")) if c else "-"


def _load() -> list[tuple[str, dict]]:
    out = []
    for p in sorted(RESULTS.rglob("*.json")):
        if "checkpoints" in p.parts:
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("kind") != "environment":   # machine records, not results
            out.append((p.relative_to(ROOT).as_posix(), d))
    return out


def _kind(d: dict) -> str:
    if _human(d):
        return "human"
    if isinstance(d.get("summary"), dict) and "pass_rate" in d["summary"] and "split" in d:
        return "eval"
    if isinstance(d.get("models"), list) and d["models"] and isinstance(d["models"][0], dict):
        return "comparison"
    if "before" in d and "after" in d and isinstance(d.get("metrics"), dict):
        return "learning"
    if "retrievers" in d:
        return "recall"
    return "other"


def _eval_table(rows: list[tuple[str, dict]]) -> list[str]:
    head = ["file", "split", "model", "prompt", "runs", "n", "commit"] + [c[1] for c in EVAL_COLS]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for path, d in rows:
        s = d["summary"]
        out.append("| " + " | ".join([f"`{path}`", d.get("split", "-"), d.get("model", "-"),
                                      str(d.get("prompt_version", "-")), str(d.get("runs", 1)), str(s.get("n", "-")),
                                      _commit(d)] + [_f(s.get(k), pct) for k, _, pct in EVAL_COLS]) + " |")
    return out


def _comparison_table(rows: list[tuple[str, dict]]) -> list[str]:
    out = []
    for path, d in rows:
        out += [f"`{path}` (commit {_commit(d) if d.get('git') else d.get('commit', '-')})", "",
                "| model | " + " | ".join(c[1] for c in EVAL_COLS) + " |", "|---|" + "---|" * len(EVAL_COLS)]
        for m in d["models"]:
            out.append("| " + m.get("model", "-") + " | " + " | ".join(_f(m.get(k), pct) for k, _, pct in EVAL_COLS) + " |")
        out.append("")
    return out


def _learning_table(rows: list[tuple[str, dict]]) -> list[str]:
    keys = ["pass_rate", "task_success", "tool_recall", "param_accuracy", "escalation_accuracy", "hallucination_rate"]
    head = ["file", "model", "split", "before -> after"] + keys
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for path, d in rows:
        m = d["metrics"]
        cells = [f"{_f(m[k]['before'], True)} -> {_f(m[k]['after'], True)}" if k in m else "-" for k in keys]
        out.append("| " + " | ".join([f"`{path}`", d.get("model", "-"), d.get("split", "-"),
                                      f"{d['before'].get('prompt_version')} -> {d['after'].get('prompt_version')}"]
                                     + cells) + " |")
    return out


def _recall_table(rows: list[tuple[str, dict]]) -> list[str]:
    out = ["| file | embedding | retriever | recall@1 | recall@3 | recall@5 | MRR | queries |", "|---|---|---|---|---|---|---|---|"]
    for path, d in rows:
        for name, r in sorted(d["retrievers"].items()):
            out.append(f"| `{path}` | {d.get('embed', '-')} | {name} | " + " | ".join(
                _f(r.get(k), True) for k in ("recall@1", "recall@3", "recall@5")) + f" | {_f(r.get('mrr'), False)} | {r.get('n', '-')} |")
    return out


def _human_table(rows: list[tuple[str, dict]]) -> list[str]:
    keys = ["n_testers", "recall", "precision", "f1", "median_minutes_per_task", "sus_mean", "task_success", "independent"]
    out = ["| file | " + " | ".join(keys) + " |", "|---|" + "---|" * len(keys)]
    for path, d in rows:
        if "app_tasks" in d:   # evaluation.user_study report: the same columns under its own names
            d = {**d, "sus_mean": (d.get("sus") or {}).get("mean") or "not collected",
                 "task_success": d.get("overall_success_rate"),
                 "independent": (d.get("completion") or {}).get("independent_rate")}
        cells = [_f(d.get(k), k in ("recall", "precision", "f1", "task_success", "independent")) for k in keys]
        out.append(f"| `{path}` | " + " | ".join(cells) + " |")
    return out


def _status(d: dict) -> str:
    """A rejected attempt says so in its own words; a target check shows met / not met. Never a score."""
    st = d.get("status")
    if isinstance(st, str) and st:
        return st.replace("|", "\\|").replace("\n", " ")
    if "meets_target" in d:
        k = d.get("min_judge_kappa")
        kappa = f"kappa {k}, " if k is not None else ""
        return f"{kappa}target {d.get('target', '-')} {'met' if d['meets_target'] else 'not met'}"
    return "-"


def _other_table(rows: list[tuple[str, dict]]) -> list[str]:
    import fnmatch
    out = ["| file | kind | model | status | command |", "|---|---|---|---|---|"]
    for path, d in rows:
        readme = next((v[0] for g, v in COMMAND_IN_README.items() if fnmatch.fnmatch(path, g)), None)
        cmd = f"`{d['command']}`".replace("|", "\\|") if d.get("command") else (f"in `{readme}`" if readme else "`-`")
        status = _status(d)
        if "/unseen_rehearsal/" in path and status == "-":
            status = "demo rehearsal; never pooled with the held-out benchmark"
        out.append(f"| `{path}` | {d.get('kind', '-')} | {', '.join(_models(d)) or '-'} | {status} | {cmd} |")
    return out


def _section(title: str, files: list[tuple[str, dict]], note: str) -> list[str]:
    out = [f"## {title}", "", note, ""]
    if not files:
        return out + ["None yet.", ""]
    groups = {"human": [], "eval": [], "comparison": [], "learning": [], "recall": [], "other": []}
    for path, d in files:
        groups[_kind(d)].append((path, d))
    render = {"human": ("Measured with people", _human_table), "eval": ("Evaluation runs", _eval_table), "comparison": ("Model comparisons (C2)", _comparison_table),
              "learning": ("Before/after on held-out (C7)", _learning_table), "recall": ("Retrieval recall@k (C6)", _recall_table),
              "other": ("Other results (simulator, ablation, judge, drift, security)", _other_table)}
    for k, rows in groups.items():
        if rows:
            title_k, fn = render[k]
            out += [f"### {title_k}", ""] + fn(rows) + [""]
    return out


def render() -> str:
    files = _load()
    human = [(p, d) for p, d in files if _human(d)]
    real = [(p, d) for p, d in files if _real(d)]
    fake = [(p, d) for p, d in files if not _real(d) and not _human(d)]
    lines = ["# Results", "",
             "Generated by `python -m scripts.results_report` from the files under `results/`. Do not edit by hand: "
             "rerun the command after adding a results file. Every file stores the `command` that produced it.", "",
             "Infrastructure failures (timeouts, refused connections) count as failed cases in every headline metric.", ""]
    lines += _section("Real-model results", real,
                      "Runs on a local Ollama model. These are the numbers to report.")
    lines += _section("Human measurements", human,
                      "Real people (C1 timing baseline, C3 user study, judge labels), measured by hand and recomputed "
                      "from the committed sheets. Nothing simulated or imputed.")
    lines += _section("Fake-model and simulated results (infrastructure checks only)", fake,
                      "The fake model is a deterministic stand-in used by tests and CI. These files prove the pipeline "
                      "runs and is scored the same way; they say nothing about model quality and are never reported "
                      "as model performance.")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="exit 1 if docs/results.md is stale")
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args(argv)
    text = render()
    if a.check:
        ok = a.out.exists() and a.out.read_text(encoding="utf-8") == text
        print("docs/results.md is up to date" if ok else "docs/results.md is stale: run python -m scripts.results_report")
        return 0 if ok else 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {a.out.relative_to(ROOT) if a.out.is_relative_to(ROOT) else a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
