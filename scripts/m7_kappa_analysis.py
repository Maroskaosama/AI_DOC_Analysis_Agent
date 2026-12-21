"""M7 human labels vs the LLM judge: confusion matrices, raw agreement, kappa and its limits.

Reads the committed samples, verdicts and both label sheets; never changes them. Adds what `llm_judge kappa`
does not report: 2x2 confusion matrices, whether kappa is defined (a rater with one constant label makes
p_e = 1 for two constant raters and kappa = 0 for any constant rater vs a varied one), prevalence-robust
supplementary statistics (PABAK, Gwet's AC1; not the decision metric), how each sheet differs from the sheet
the sampler wrote, and which human "pass" labels rest on a value the shown evidence does not contain.

    python -m scripts.m7_kappa_analysis            # -> results/judge_kappa_analysis_ollama-qwen2.5-3b_seed42.json
    python -m scripts.m7_kappa_analysis --samples <samples.jsonl> --verdicts <verdicts.json> --labels <A.csv> <B.csv> --out <new.json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

from evaluation.llm_judge import KAPPA_TARGET, _norm, cohen_kappa, read_labels, read_sheet, write_label_sheet

ROOT = Path(__file__).resolve().parents[1]
TAG = "ollama-qwen2.5-3b_seed42"
CATS = ("pass", "fail")


def _rel(p: Path) -> str:
    return str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p)


def confusion(a: list[str], b: list[str]) -> dict:
    """rows = first rater, columns = second rater."""
    return {x: {y: sum(1 for p, q in zip(a, b) if p == x and q == y) for y in CATS} for x in CATS}


def pair_stats(a: list[str], b: list[str]) -> dict:
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in CATS)
    pi = {c: (a.count(c) + b.count(c)) / (2 * n) for c in CATS}  # Gwet: mean prevalence per category
    pe_ac1 = sum(p * (1 - p) for p in pi.values()) / (len(CATS) - 1)
    constant = [name for name, r in (("first", a), ("second", b)) if len(set(r)) == 1]
    defined = pe < 1.0
    return {
        "n": n, "confusion": confusion(a, b), "agreement": round(po, 4), "expected_agreement": round(pe, 4),
        "kappa": round((po - pe) / (1 - pe), 4) if defined else None,
        "kappa_defined": defined,
        "kappa_tool_value": cohen_kappa(a, b),  # what `llm_judge kappa` prints (1.0 by convention when p_e = 1)
        "constant_raters": constant,
        "pass_rate": {"first": round(a.count("pass") / n, 4), "second": round(b.count("pass") / n, 4)},
        "supplementary_not_decision": {"pabak": round(2 * po - 1, 4),
                                       "gwet_ac1": round((po - pe_ac1) / (1 - pe_ac1), 4)},
    }


def sheet_vs_sampler(sheet: Path, samples: list[dict]) -> dict:
    """Which non-label fields differ from the blind sheet `llm_judge sample` wrote (e.g. a spreadsheet
    reformatting dates on save). Labels are not compared."""
    gen = Path(tempfile.mkdtemp()) / "gen.csv"
    write_label_sheet(gen, samples)
    want, got = read_sheet(gen), read_sheet(sheet)
    diffs = []
    if [r["sample_id"] for r in want] != [r["sample_id"] for r in got]:
        diffs.append({"sample_id": "*", "field": "sample_id order or set"})
    for w, g in zip(want, got):
        for f in ("question", "reference", "answer", "evidence"):
            if w[f] != g.get(f):
                diffs.append({"sample_id": w["sample_id"], "field": f, "sampler": w[f], "sheet": g.get(f)})
    return {"rows": len(got), "differences": diffs}


def unsupported_passes(sheet: Path, samples: dict[str, dict], labels: dict[str, str]) -> list[str]:
    """Answerable items labelled pass whose reference value is absent from the evidence shown in the sheet."""
    out = []
    for r in read_sheet(sheet):
        s = samples[r["sample_id"]]
        if labels.get(r["sample_id"]) != "pass" or s["reference"] == "NOT IN DOCUMENT":
            continue
        if not any(_norm(f) in _norm(r["evidence"]) for f in s.get("forms") or [s["reference"]]):
            out.append(r["sample_id"])
    return out


MIN_KNOWN_WRONG_FAILED = 18  # acceptance check fixed before the fresh round 2 attempt (m7_judge_kappa.md, 5b)


def page_reference(samples: list[dict]) -> dict[str, str]:
    """Deterministic pass/fail per item: a replaced (known-wrong) answer fails; any other answer is graded by the
    full cited-page check (reference value in the answer and on a cited page; "not found" for NOT IN DOCUMENT)."""
    from scripts.m7_judge_analysis import cited_page_check

    page = cited_page_check(samples)["verdicts"]
    return {s["sample_id"]: "fail" if s.get("perturbed") else page[s["sample_id"]] for s in samples}


def analyse(samples_path: Path, verdicts_path: Path, sheets: list[Path], reference: bool = False) -> dict:
    samples = [json.loads(line) for line in samples_path.read_text().splitlines() if line.strip()]
    by_id = {s["sample_id"]: s for s in samples}
    verdicts = json.loads(verdicts_path.read_text())
    judge = {k: v["verdict"] for k, v in verdicts["verdicts"].items()}
    raters = {"judge": judge}
    sheet_info = {}
    for i, p in enumerate(sheets):
        name = f"human_{chr(65 + i)}"
        raters[name] = read_labels(p)
        sheet_info[name] = {"file": _rel(p),
                            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                            "labelled": len(raters[name]), "notes": sum(bool((r.get("notes") or "").strip())
                                                                       for r in read_sheet(p)),
                            "vs_sampler": sheet_vs_sampler(p, samples),
                            "pass_without_visible_value": unsupported_passes(p, by_id, raters[name])}
    ids = sorted(judge)
    names = list(raters)
    pairs = {}
    for i, x in enumerate(names):
        for y in names[i + 1:]:
            pairs[f"{x}_vs_{y}"] = pair_stats([raters[x][k] for k in ids], [raters[y][k] for k in ids])
    shas = {v["sha256"] for v in sheet_info.values()}
    judge_kappas = [v["kappa"] for k, v in pairs.items() if k.startswith("judge_vs_")]
    disagreements = sorted(k for k in ids if len({r[k] for r in raters.values()}) > 1)
    not_found = {s["sample_id"] for s in samples if s["reference"] == "NOT IN DOCUMENT"}
    perturbed = {s["sample_id"] for s in samples if s.get("perturbed")}
    known_wrong = None
    if perturbed:  # round 2: answers replaced by a wrong value must be failed by every rater
        known_wrong = {"n": len(perturbed), "failed_by": {r: sum(raters[r].get(k) == "fail" for k in perturbed)
                                                          for r in raters},
                       "unchanged_answers_failed_by": {r: sum(raters[r].get(k) == "fail" for k in set(ids) - perturbed)
                                                       for r in raters}}
    acceptance = None
    if perturbed:
        need = min(MIN_KNOWN_WRONG_FAILED, len(perturbed))
        acceptance = {"rule": f"a human sheet counts only if it fails at least {need} of the {len(perturbed)} "
                              "known-wrong answers", **{h: {"known_wrong_failed": known_wrong["failed_by"][h],
                                                           "accepted": known_wrong["failed_by"][h] >= need}
                                                       for h in raters if h != "judge"}}
    ref = None
    if reference:  # automated diagnostic of the judge, never the C9 number (C9 is judge vs human labels)
        truth = page_reference(samples)
        ref = {"note": "deterministic reference (known-wrong = fail, else full cited-page check); not the C9 metric",
               "fail_items": sorted(k for k, v in truth.items() if v == "fail"),
               "pairs": {f"{r}_vs_reference": pair_stats([raters[r][k] for k in ids], [truth[k] for k in ids])
                         for r in raters}}
    rejected = acceptance is not None and not all(v["accepted"] for k, v in acceptance.items() if k != "rule")
    return {
        "status": "rejected: human sheets fail the acceptance check; not a reportable kappa" if rejected else "ok",
        "acceptance_check": acceptance,
        "reference_check": ref,
        "known_wrong_answers": known_wrong,
        "kind": "experiment", "tag": samples_path.stem.removeprefix("samples_"), "samples": _rel(samples_path),
        "verdicts": _rel(verdicts_path), "judge_prompt": verdicts.get("judge_prompt"),
        "target": KAPPA_TARGET, "sheets": sheet_info, "sheets_byte_identical": len(sheets) > 1 and len(shas) == 1,
        "pairs": pairs,
        "min_judge_kappa": min((k for k in judge_kappas if k is not None), default=None),
        "meets_target": not rejected and all(k is not None and k >= KAPPA_TARGET for k in judge_kappas),
        "judge_human_disagreements": {
            "items": disagreements,
            "not_found_items": sorted(set(disagreements) & not_found),
            "answerable_items": sorted(set(disagreements) - not_found),
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--samples", type=Path, default=ROOT / f"evaluation/judge/samples_{TAG}.jsonl")
    p.add_argument("--verdicts", type=Path, default=ROOT / f"evaluation/judge/verdicts_{TAG}.json")
    p.add_argument("--labels", type=Path, nargs="+",
                   default=[ROOT / f"evaluation/judge/labels/{TAG}_{w}.csv" for w in "AB"])
    p.add_argument("--out", type=Path, default=ROOT / f"results/judge_kappa_analysis_{TAG}.json")
    p.add_argument("--page-reference", action="store_true",
                   help="also compare every rater with the deterministic reference (parses the DEV documents)")
    a = p.parse_args(argv)
    if a.out.exists():
        raise SystemExit(f"{a.out} exists: results are append-only, pass --out <new file>")
    rep = {"command": "python -m scripts.m7_kappa_analysis " + " ".join(sys.argv[1:] if argv is None else argv),
           **analyse(a.samples.resolve(), a.verdicts.resolve(), [x.resolve() for x in a.labels], a.page_reference)}
    rep["command"] = rep["command"].strip()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rep, indent=2) + "\n")
    for k, v in rep["pairs"].items():
        print(f"{k:22} agreement={v['agreement']} kappa={v['kappa']} (tool {v['kappa_tool_value']}) "
              f"constant={v['constant_raters']} AC1={v['supplementary_not_decision']['gwet_ac1']}")
    print(f"target kappa >= {KAPPA_TARGET}: {'met' if rep['meets_target'] else 'NOT met'} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
