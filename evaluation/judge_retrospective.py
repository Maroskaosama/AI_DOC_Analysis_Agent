"""Retrospective judge-human agreement on the M7 follow-up items (C9), kept apart from the pre-registered analysis.

The follow-up protocol needs human labels sealed before the judge runs, and `evaluation.judge_followup analyse` refuses
anything else. This command answers a different question: how far do labels collected *after* the judge ran agree with the
stored verdicts? It never runs a model, never touches a seal or an earlier file, and marks its output "retrospective".
The output holds no rater name, item id, label or answer key. Protocol section 11: docs/experiments/m7_followup_protocol.md.

    python -m evaluation.judge_retrospective --dir <unzipped original evidence> --labels <rater_1.json> <rater_2.json> \
        [--other-export <second export of one session>]
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from fractions import Fraction
from pathlib import Path

from evaluation import judge_followup as F

DECLARED = (*F.DECLARATIONS, "labelled_m7_before")


def plain_kappa(a: list[str], b: list[str]) -> float | None:
    """Cohen's kappa in exact fractions, sharing no code with the project's own function."""
    n = len(a)
    table = {(x, y): sum(p == x and q == y for p, q in zip(a, b)) for x in ("pass", "fail") for y in ("pass", "fail")}
    seen = Fraction(table["pass", "pass"] + table["fail", "fail"], n)
    row, col = table["pass", "pass"] + table["pass", "fail"], table["pass", "pass"] + table["fail", "pass"]
    chance = Fraction(row * col + (n - row) * (n - col), n * n)
    return None if chance == 1 else round(float((seen - chance) / (1 - chance)), 4)


def _without_items(x: dict) -> dict:
    """Counts only: the ids of the errors would give away part of the answer key."""
    return {k: ({a: b for a, b in v.items() if a != "items"} if isinstance(v, dict) else v) for k, v in x.items()}


def _labels(sheet: dict) -> dict[str, str]:
    return {k: v["label"] for k, v in sheet["labels"].items()}


def _when(t: str) -> datetime:
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def evaluate(folder: Path, files: list[Path], other_export: Path | None = None) -> dict:
    p, made, vfile = F.protocol(), F._load(folder / "items.json"), F._load(folder / "verdicts.json")
    key = F._load(folder / "KEY_do_not_open_before_sealing.json")["key"]
    if vfile["protocol_sha256"] != F.protocol_sha():
        raise SystemExit("REFUSED: the verdicts were made with another protocol")
    items = {i["id"]: i for i in made["items"]}
    ids, judge = list(items), {k: v["verdict"] for k, v in vfile["verdicts"].items()}
    if set(judge) != set(ids):
        raise SystemExit("REFUSED: the verdicts do not cover exactly the sampled items")
    sheets = [F.read_sheet(f, items, made.get("created_at", "")) for f in files]
    if len({s["name"].strip().lower() for s in sheets}) != 2 or len({s["rater"] for s in sheets}) != 2:
        raise SystemExit("REFUSED: the two sheets must come from different people and different pages")
    if any(_when(s["started_at"]) <= _when(vfile["created_at"]) for s in sheets):
        raise SystemExit("REFUSED: labels from before the judge ran belong to `judge_followup seal` and `analyse`")

    humans, raters = {}, []
    for path, s in zip(files, sheets):
        lab, times = _labels(s), F.timing(s, made.get("created_at", ""))
        check = F.acceptance(lab, key)
        if not check["accepted"]:
            raise SystemExit(f"REFUSED: {path.name} fails the attention check fixed in the protocol")
        humans[f"rater_{s['rater']}"] = lab
        raters.append({"rater": s["rater"], "sha256": F._sha(path.read_bytes()), "declarations": {k: s["declarations"].get(k) for k in DECLARED},
                       "first_label": times["first_label"], "last_label": times["last_label"], "exported_at": s["exported_at"],
                       "minutes": times["minutes"], "hours_after_judge": round(
                           (_when(s["started_at"]) - _when(vfile["created_at"])).total_seconds() / 3600, 1), "attention_check": check})
    (n1, h1), (n2, h2) = humans.items()
    agreed = [k for k in ids if h1[k] == h2[k]]
    boot, seed, target = p["scoring"]["bootstrap"], p["seed"], p["scoring"]["target_kappa"]
    pairs = {f"judge_vs_{n}": (judge, h, ids) for n, h in humans.items()}
    pairs |= {"judge_vs_consensus": (judge, h1, agreed), "rater_vs_rater": (h1, h2, ids)}
    results = {}
    for name, (a, b, of) in pairs.items():
        results[name] = _without_items(F.compare(a, b, of, boot, seed))
        again = plain_kappa([a[k] for k in of], [b[k] for k in of])
        if again != results[name]["kappa"]:
            raise SystemExit(f"STOPPED: two calculations of {name} differ: {results[name]['kappa']} and {again}")
        results[name]["kappa_second_calculation"] = again
    lowest = min((results[f"judge_vs_{n}"]["kappa"] for n in humans), key=lambda k: -2 if k is None else k)
    reached = lowest is not None and lowest >= target

    truth = {k: F.expected_label(key[k], items[k]) for k in ids}
    same = {"note": "how many of the labels are the same", "answer_key": {n: sum(h[k] == truth[k] for k in ids) for n, h in humans.items()}}
    if (folder / "sealed.json").exists():
        _, _, _, first = F.load_sealed(folder)
        same["first_sealed_files"] = {n: sum(h[k] == first[n][k] for k in ids) for n, h in humans.items() if n in first}
    out = {
        "status": f"retrospective, labels collected after the judge ran: lowest judge kappa {lowest}, numerical threshold {target} "
                  f"{'reached' if reached else 'not reached'}; not the pre-registered result; the original M7 result "
                  "(0.4490, not met) is unchanged",
        "kind": "analysis", "study": "M7 follow-up, retrospective agreement evaluation", "pre_registered": False, "split": p["split"],
        "seed": seed, "judge_model": vfile["model"], "judge_model_digest": vfile["model_digest"], "protocol_sha256": F.protocol_sha(),
        "items_created_at": made.get("created_at"), "judged_at": vfile["created_at"],
        "verdicts_sha256": F._sha((folder / "verdicts.json").read_bytes()),
        "threshold": target, "min_judge_kappa": lowest, "numerical_threshold_reached": reached, **results,
        "invalid_judge_outputs": sum(v["invalid"] for v in vfile["verdicts"].values()), "same_labels_as": same, "raters": raters,
    }
    if other_export:
        o = F._load(other_export)
        s = next((x for x in sheets if x["rater"] == o["rater"]), None)
        if s is None:
            raise SystemExit("REFUSED: --other-export must be another export of one of the two sheets")
        out["other_export"] = {"rater": o["rater"], "sha256": F._sha(other_export.read_bytes()), "exported_at": o["exported_at"],
                               "same_labels_and_times": o["labels"] == s["labels"], "same_name": o["name"] == s["name"],
                               "different_declarations": [k for k in DECLARED if o["declarations"].get(k) != s["declarations"].get(k)]}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", type=Path, required=True, help="the original evidence, unzipped")
    ap.add_argument("--labels", type=Path, nargs=2, required=True)
    ap.add_argument("--other-export", type=Path)
    ap.add_argument("--out", type=Path, default=F.OUT_DIR / "retrospective_agreement_seed44.json")
    a = ap.parse_args(argv)
    rep = evaluate(a.dir, a.labels, a.other_export)
    cmd = "python -m evaluation.judge_retrospective --dir <original evidence> --labels <rater 1> <rater 2>" + (
        " --other-export <other export>" if a.other_export else "")
    F._write_new(a.out, F._dump({"command": cmd, **rep}))
    for name in ("judge_vs_rater_1", "judge_vs_rater_2", "judge_vs_consensus", "rater_vs_rater"):
        if x := rep.get(name):
            print(f"{name:20} n={x['n']} kappa={x['kappa']} (again {x['kappa_second_calculation']}) 95% CI {x['kappa_ci95']} "
                  f"agreement={x['agreement']} FP={x['false_positives']['n']} FN={x['false_negatives']['n']}")
    print(f"{rep['status']}\n-> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
