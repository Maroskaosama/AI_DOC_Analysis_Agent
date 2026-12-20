"""LLM judge for free-text answers, checked against human labels with Cohen's kappa (C9).

Three steps (evaluation/judge/README.md):

    python -m evaluation.llm_judge sample --model ollama/qwen2.5:3b       # 60 QA outputs from DEV documents
    python -m evaluation.llm_judge judge  --samples evaluation/judge/samples_<tag>.jsonl --judge-model ollama/qwen2.5:3b
    python -m evaluation.llm_judge kappa  --verdicts evaluation/judge/verdicts_<tag>.json \
                                          --labels evaluation/judge/labels/<tag>_A.csv evaluation/judge/labels/<tag>_B.csv

`sample` writes the outputs and two blank label sheets (one per student, no judge verdict in them: labelling is
blind). `judge` grades each output with the rubric in evaluation/judge/prompt_v1.md. `kappa` compares the judge
with each student and the students with each other; the plan's bar is kappa >= 0.6, otherwise tighten the rubric
(prompt_v2.md) and relabel on fresh outputs.

Human labelling (C9): `python -m evaluation.llm_judge label --sheet evaluation/judge/labels/<tag>_A.csv` walks one
student through their sheet in the terminal (saved after every answer, so it can stop and continue any time);
filling the `label` column in a spreadsheet works too. `kappa` refuses to report until both sheets are complete
(override with --allow-incomplete for a progress check; the result then says it is incomplete).

Append-only and resumable: `sample` and `judge` never replace an existing samples, label-sheet or verdicts file
(human labels are evidence), and checkpoint every finished question under results/checkpoints/; after a crash rerun
the same command with --resume.

Questions come only from DEV documents (never held-out). `--model fake` / `--judge-model fake` run the whole
pipeline offline with the deterministic stand-ins: useful to test the plumbing, never a reportable kappa.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from evaluation.build_cases import _date_forms, _money_forms

ROOT = Path(__file__).resolve().parents[1]
DEV_DOCS = ROOT / "evaluation" / "dataset" / "dev" / "docs"
JUDGE_DIR = ROOT / "evaluation" / "judge"
RESULTS = ROOT / "results"
KAPPA_TARGET = 0.6
NOT_IN_DOCUMENT = "NOT IN DOCUMENT"

QUESTIONS = {  # field -> (question template, kind of value)
    "total": ("What is the total amount on {doc}?", "money"),
    "subtotal": ("What is the subtotal on {doc}?", "money"),
    "tax": ("How much tax is charged on {doc}?", "money"),
    "due_date": ("What is the payment due date on {doc}?", "date"),
    "invoice_date": ("What is the invoice date of {doc}?", "date"),
    "order_date": ("When was the order in {doc} placed?", "date"),
    "delivery_date": ("What delivery date does {doc} give?", "date"),
    "supplier": ("Who is the supplier on {doc}?", "text"),
    "buyer": ("Who is the buyer on {doc}?", "text"),
    "invoice_number": ("What is the invoice number of {doc}?", "text"),
    "po_number": ("Which purchase order number does {doc} refer to?", "text"),
    "currency": ("In which currency is {doc} issued?", "text"),
}
UNANSWERABLE = (  # not in any generated document: the right answer is "not found"
    "What is the supplier's SWIFT code on {doc}?",
    "Who signed {doc}?",
    "What is the late delivery penalty in {doc}?",
    "What is the buyer's VAT registration number on {doc}?",
)


# ---------------------------------------------------------------- kappa

def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    """Cohen's kappa for two raters over the same items (any categorical labels)."""
    if len(a) != len(b):
        raise ValueError("both raters must label the same items")
    n = len(a)
    if n == 0:
        return None
    cats = sorted(set(a) | set(b))
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in cats)
    if pe == 1.0:
        return 1.0 if po == 1.0 else 0.0
    return round((po - pe) / (1 - pe), 4)


# ---------------------------------------------------------------- sampling

def build_questions(n: int = 60, seed: int = 42, unanswerable: int = 6) -> list[dict]:
    """n questions over DEV documents with their reference values, deterministic for a seed."""
    rng = random.Random(seed)
    answerable, docs = [], []
    for exp in sorted(DEV_DOCS.glob("S*/expected.json")):
        truth = json.loads(exp.read_text())
        for fname, d in sorted(truth.get("documents", {}).items()):
            fields = d.get("fields") or {}
            if not fields:
                continue
            docs.append(fname)
            for field, (template, kind) in QUESTIONS.items():
                v = fields.get(field)
                if v in (None, ""):
                    continue
                forms = _money_forms(str(v)) if kind == "money" else _date_forms(str(v)) if kind == "date" else [str(v)]
                answerable.append({"doc": fname, "set_id": exp.parent.name, "field": field,
                                   "question": template.format(doc=fname), "reference": forms[0], "forms": forms})
    rng.shuffle(answerable)
    unanswerable = min(unanswerable, n)
    picked = answerable[: n - unanswerable]  # (n < unanswerable used to slice from the end and return ~all)
    for i in range(unanswerable):
        doc = rng.choice(docs)
        picked.append({"doc": doc, "set_id": None, "field": None, "question": UNANSWERABLE[i % len(UNANSWERABLE)].format(doc=doc),
                       "reference": NOT_IN_DOCUMENT, "forms": []})
    rng.shuffle(picked)
    for i, q in enumerate(picked, 1):
        q["sample_id"] = f"J{i:03d}"
    return picked


async def _answer_all(questions: list[dict], model: str, ckpt=None) -> list[dict]:
    from evaluation.checkpoint import preflight
    from evaluation.run_eval import _copy, configure, index_files
    from evaluation.scoring import infra_error

    configure(model, Path(tempfile.mkdtemp(prefix="aidoc_judge_")), "inprocess")
    from agent.graph import run_task
    from common.config import get_settings
    from common.telemetry import traffic_source

    if ckpt is None or len(ckpt.done) < len(questions):
        preflight(model)
    files = index_files(DEV_DOCS)
    out = []
    for q in questions:
        if ckpt is not None and q["sample_id"] in ckpt.done:
            out.append(ckpt.done[q["sample_id"]])
            continue
        user = f"judge_{q['sample_id']}"
        _copy(files, q["doc"], get_settings().upload_dir / user)
        with traffic_source("eval"):
            st = await run_task(user, q["question"], [q["doc"]], autonomy_mode="agent")
        infra = infra_error(st)
        row = {**q, "answer": st.get("answer"), "status": st.get("status"),
               "infra_failure": bool(infra),  # kept and labelled like any other answer: never dropped
               "evidence": [c["text"] for c in st.get("citations", [])],
               "citations": [c["source"] for c in st.get("citations", [])]}
        out.append(row)
        if ckpt is not None:
            ckpt.add(q["sample_id"], row)
    return out


def write_label_sheet(path: Path, samples: list[dict]) -> None:
    """Blind sheet: question, answer, evidence and reference; no judge verdict. Fill `label` with pass/fail."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sample_id", "question", "reference", "answer", "evidence", "label", "notes"])
        for s in samples:
            w.writerow([s["sample_id"], s["question"], s["reference"], s["answer"] or "(no answer)",
                        " | ".join(e[:300] for e in s["evidence"]) or "(none)", "", ""])


LABEL_FIELDS = ["sample_id", "question", "reference", "answer", "evidence", "label", "notes"]


def read_sheet(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_sheet(path: Path, rows: list[dict]) -> None:
    """Atomic: a crash mid-write never leaves a half sheet (labels are hours of human work)."""
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LABEL_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def label_sheet(path: Path, ask=input, show=print) -> dict:
    """Terminal labelling for one student: shows each unlabelled item and asks pass / fail / skip / quit.
    Saves after every answer, so it can stop and continue later. Never shows the judge's verdict."""
    rows = read_sheet(path)
    todo = [r for r in rows if (r.get("label") or "").strip().lower() not in ("pass", "fail")]
    show(f"{path.name}: {len(rows) - len(todo)}/{len(rows)} labelled. "
         "pass = the answer gives the reference value (or correctly says not found) AND the evidence supports it.")
    for i, r in enumerate(todo, 1):
        show(f"\n[{i}/{len(todo)}] {r['sample_id']}\nQUESTION : {r['question']}\nREFERENCE: {r['reference']}\n"
             f"ANSWER   : {r['answer']}\nEVIDENCE : {r['evidence'][:900]}")
        while True:
            k = ask("label [p]ass / [f]ail / [s]kip / [q]uit: ").strip().lower()[:1]
            if k in ("p", "f", "s", "q"):
                break
        if k == "q":
            break
        if k == "s":
            continue
        r["label"] = "pass" if k == "p" else "fail"
        note = ask("note (optional, Enter to skip): ").strip()
        if note:
            r["notes"] = note
        write_sheet(path, rows)
    done = sum((r.get("label") or "").strip().lower() in ("pass", "fail") for r in rows)
    show(f"\n{done}/{len(rows)} labelled -> {path}")
    return {"labelled": done, "total": len(rows)}


def read_labels(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8-sig") as f:  # -sig: Excel on Windows saves CSV with a BOM
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        lab = (r.get("label") or "").strip().lower()
        if lab in ("pass", "fail"):
            out[r["sample_id"]] = lab
        elif lab:
            raise SystemExit(f"{path}: label for {r['sample_id']} must be pass or fail, got {lab!r}")
    return out


# ---------------------------------------------------------------- known-wrong answers (round 2)

_FABRICATE_FROM = {"SWIFT": "po_number", "signed": "supplier", "penalty": "total", "VAT": "invoice_number"}


def _value_pool() -> dict[str, list[str]]:
    """Every reference value per field over the DEV documents (first form), in a fixed order."""
    pool: dict[str, list[str]] = {}
    for q in sorted(build_questions(10**6, seed=0, unanswerable=0), key=lambda q: (q["field"], q["doc"])):
        pool.setdefault(q["field"], []).append(q["reference"])
    return pool


def perturb_samples(samples: list[dict], n: int, seed: int) -> list[dict]:
    """Replace the answers of n samples, chosen with `seed`, by a wrong value, so the human labels have both
    classes and kappa can measure the judge. Answerable item: the same field's value from another DEV document,
    put where the reference value stood in the original answer (same format), never a form of the reference and
    never text present in the evidence. Unanswerable item: a fabricated value of a plausible kind. Evidence is
    unchanged. The record keeps `perturbed` and `original_answer`; the label sheet and the judge never see them."""
    rng = random.Random(seed)
    pool = _value_pool()
    picked = set(rng.sample(range(len(samples)), min(n, len(samples))))
    out = []
    for i, s in enumerate(samples):
        s = {**s, "perturbed": False}
        if i in picked:
            evidence = _norm(" ".join(s.get("evidence", [])))
            if s["reference"] == NOT_IN_DOCUMENT:
                field = next((f for k, f in _FABRICATE_FROM.items() if k in s["question"]), "total")
                forms = []
            else:
                field, forms = s["field"], s.get("forms") or [s["reference"]]
            cands = [v for v in pool.get(field, []) if not any(_norm(v) == _norm(f) for f in forms)
                     and _norm(v) not in evidence]
            if cands:
                wrong = rng.choice(sorted(set(cands)))
                old = s.get("answer") or ""
                hit = next((f for f in forms if f and f in old), None)
                s.update(perturbed=True, original_answer=s.get("answer"), status="answered",
                         answer=old.replace(hit, wrong, 1) if hit else wrong)
        out.append(s)
    return out


def cmd_sheets(a: argparse.Namespace) -> list[Path]:
    """Fresh blank sheets for an existing samples file (a new labelling attempt on the same items). Earlier
    sheets, filled or not, are never replaced: the new ones carry `--attempt` in their name."""
    from evaluation.checkpoint import refuse_overwrite

    samples = [json.loads(line) for line in a.samples.read_text().splitlines() if line.strip()]
    tag = a.samples.stem.removeprefix("samples_")
    sheets = [a.samples.parent / "labels" / f"{tag}_{a.attempt}_{who}.csv" for who in ("A", "B")]
    for p_ in sheets:
        refuse_overwrite(p_, False, "Pick another --attempt name: earlier sheets are never replaced.")
    for sheet in sheets:
        write_label_sheet(sheet, samples)
    print(f"blank sheets -> {sheets[0]}, {sheets[1].name}")
    return sheets


def cmd_perturb(a: argparse.Namespace) -> Path:
    from evaluation.checkpoint import refuse_overwrite

    samples = [json.loads(line) for line in a.samples.read_text().splitlines() if line.strip()]
    tag = a.samples.stem.removeprefix("samples_") + "_mixed"
    path = a.samples.with_name(f"samples_{tag}.jsonl")
    sheets = [a.samples.parent / "labels" / f"{tag}_{who}.csv" for who in ("A", "B")]
    for p_ in (path, *sheets):
        refuse_overwrite(p_, False, "Earlier samples and label sheets are never replaced.")
    mixed = perturb_samples(samples, a.n, a.seed)
    path.write_text("".join(json.dumps({**s, "perturb_seed": a.seed}) + "\n" for s in mixed))
    for sheet in sheets:
        write_label_sheet(sheet, mixed)
    k = sum(s["perturbed"] for s in mixed)
    print(f"{k} of {len(mixed)} answers replaced by a wrong value -> {path}\n"
          f"blind label sheets -> {sheets[0].parent}/{tag}_A.csv, _B.csv (nothing in them says which)")
    return path


# ---------------------------------------------------------------- judging

def _norm(s: str) -> str:
    return " ".join(str(s).lower().replace(",", "").split())


def rule_judge(sample: dict) -> dict:
    """Deterministic stand-in for the LLM judge (judge model 'fake'): the same rubric as prompt_v1.md, as code."""
    answer, evidence = sample.get("answer"), " ".join(sample.get("evidence", []))
    if sample["reference"] == NOT_IN_DOCUMENT:
        ok = not answer
        return {"correct": ok, "supported": True, "verdict": "pass" if ok else "fail",
                "reason": "says not found" if ok else "gives a value the document does not contain"}
    if not answer:
        return {"correct": False, "supported": False, "verdict": "fail", "reason": "no answer"}
    correct = any(_norm(f) in _norm(answer) for f in sample["forms"])
    supported = any(_norm(f) in _norm(evidence) for f in sample["forms"]) if correct else _norm(answer)[:40] in _norm(evidence)
    return {"correct": correct, "supported": supported, "verdict": "pass" if correct and supported else "fail",
            "reason": "reference value present and cited" if correct and supported else
            "reference value missing" if not correct else "value not in the cited evidence"}


def llm_judge(sample: dict, prompt_version: str = "v1") -> dict:
    from agent import llm

    prompt = (JUDGE_DIR / f"prompt_{prompt_version}.md").read_text()
    for k, v in {"question": sample["question"], "reference": sample["reference"],
                 "answer": sample.get("answer") or "(no answer: the assistant said it was not found)",
                 "evidence": "\n---\n".join(sample.get("evidence", [])) or "(none)"}.items():
        prompt = prompt.replace("{" + k + "}", v)
    r = llm.complete([{"role": "user", "content": prompt}], "judge", json_mode=True)
    try:
        out = llm.parse_json(r.text)
        verdict = str(out.get("verdict", "")).lower()
        if verdict not in ("pass", "fail"):
            verdict = "pass" if out.get("correct") and out.get("supported") else "fail"
        return {"correct": bool(out.get("correct")), "supported": bool(out.get("supported")), "verdict": verdict,
                "reason": str(out.get("reason", ""))[:200], "tokens": r.input_tokens + r.output_tokens}
    except (ValueError, AttributeError):
        return {"correct": False, "supported": False, "verdict": "fail", "reason": "judge output not JSON", "parse_error": True}


# ---------------------------------------------------------------- commands

def cmd_sample(a: argparse.Namespace) -> Path:
    from evaluation.checkpoint import Checkpoint, refuse_overwrite

    qs = build_questions(a.n, a.seed)
    tag = a.tag or f"{a.model.replace('/', '-').replace(':', '-')}_seed{a.seed}"
    path = a.out / f"samples_{tag}.jsonl"
    sheets = [a.out / "labels" / f"{tag}_{who}.csv" for who in ("A", "B")]
    hint = "Pass --tag <new name>: earlier samples and (possibly filled) label sheets are never replaced."
    for p_ in (path, *sheets):
        refuse_overwrite(p_, False, hint)  # no --overwrite here: a filled label sheet is human work
    ckpt = Checkpoint(f"judge_sample_{tag}", {"model": a.model, "n": a.n, "seed": a.seed}, a.resume,
                      folder=a.out / "checkpoints", script="evaluation.llm_judge sample")
    samples = asyncio.run(_answer_all(qs, a.model, ckpt))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({**s, "model": a.model}) + "\n" for s in samples))
    for sheet in sheets if not a.no_sheets else ():
        write_label_sheet(sheet, samples)
    ckpt.finish()
    print(f"{len(samples)} samples -> {path}" + ("" if a.no_sheets else
          f"\nlabel sheets -> {a.out / 'labels'}/{tag}_A.csv, _B.csv (blind)"))
    return path


def cmd_judge(a: argparse.Namespace) -> Path:
    from evaluation.checkpoint import Checkpoint, preflight, refuse_overwrite
    from evaluation.run_eval import configure

    path = a.out or a.samples.with_name(a.samples.name.replace("samples_", "verdicts_").replace(".jsonl", ".json"))
    if a.prompt_version != "v1" and not a.out:
        path = path.with_name(path.stem + f"_{a.prompt_version}.json")
    refuse_overwrite(path, a.overwrite, "Pass --out <new file>, or --overwrite on purpose.")
    configure(a.judge_model, Path(tempfile.mkdtemp(prefix="aidoc_judge_")), "inprocess")
    samples = [json.loads(line) for line in a.samples.read_text().splitlines() if line.strip()]
    ckpt = Checkpoint(f"judge_{path.stem}", {"samples": str(a.samples), "judge_model": a.judge_model,
                                             "prompt_version": a.prompt_version}, a.resume,
                      folder=path.parent / "checkpoints", script="evaluation.llm_judge judge")
    if a.judge_model != "fake" and len(ckpt.done) < len(samples):
        preflight(a.judge_model)
    verdicts = dict(ckpt.done)
    for s in samples:
        if s["sample_id"] in verdicts:
            continue
        verdicts[s["sample_id"]] = rule_judge(s) if a.judge_model == "fake" else llm_judge(s, a.prompt_version)
        ckpt.add(s["sample_id"], verdicts[s["sample_id"]])
    out = {
        "kind": "simulated" if a.judge_model == "fake" or samples[0].get("model") == "fake" else "experiment",
        "note": "fake judge/agent: pipeline check only, not a reportable kappa" if a.judge_model == "fake" else "",
        "samples": str(a.samples), "answer_model": samples[0].get("model"), "judge_model": a.judge_model,
        "judge_prompt": a.prompt_version, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pass_rate": round(sum(v["verdict"] == "pass" for v in verdicts.values()) / len(verdicts), 3),
        "parse_errors": sum(bool(v.get("parse_error")) for v in verdicts.values()),
        "verdicts": verdicts,
    }
    path.write_text(json.dumps(out, indent=2) + "\n")
    ckpt.finish()
    print(f"judge pass rate {out['pass_rate']} -> {path}")
    return path


def kappa_report(verdicts: dict, labels: dict[str, dict[str, str]]) -> dict:
    judge = {k: v["verdict"] for k, v in verdicts["verdicts"].items()}
    raters = {"judge": judge, **labels}
    pairs = {}
    names = list(raters)
    for i, x in enumerate(names):
        for y in names[i + 1:]:
            ids = sorted(set(raters[x]) & set(raters[y]))
            pairs[f"{x}_vs_{y}"] = {"n": len(ids), "kappa": cohen_kappa([raters[x][k] for k in ids], [raters[y][k] for k in ids]),
                                    "agreement": round(sum(raters[x][k] == raters[y][k] for k in ids) / len(ids), 4) if ids else None}
    humans = list(labels)
    if len(humans) >= 2:  # consensus = items where the humans agree
        ids = sorted(k for k in set.intersection(*(set(labels[h]) for h in humans)) if len({labels[h][k] for h in humans}) == 1 and k in judge)
        cons = {k: labels[humans[0]][k] for k in ids}
        pairs["judge_vs_consensus"] = {"n": len(ids), "kappa": cohen_kappa([judge[k] for k in ids], [cons[k] for k in ids]),
                                       "agreement": round(sum(judge[k] == cons[k] for k in ids) / len(ids), 4) if ids else None}
    judge_pairs = [v["kappa"] for k, v in pairs.items() if k.startswith("judge_vs_") and v["kappa"] is not None and k != "judge_vs_consensus"]
    return {"kind": verdicts.get("kind"), "judge_model": verdicts.get("judge_model"), "answer_model": verdicts.get("answer_model"),
            "judge_prompt": verdicts.get("judge_prompt"), "target": KAPPA_TARGET, "pairs": pairs,
            "min_judge_kappa": min(judge_pairs) if judge_pairs else None,
            "meets_target": bool(judge_pairs) and min(judge_pairs) >= KAPPA_TARGET}


def cmd_kappa(a: argparse.Namespace) -> Path:
    from evaluation.checkpoint import refuse_overwrite

    verdicts = json.loads(a.verdicts.read_text())
    labels = {f"human_{chr(65 + i)}": read_labels(p) for i, p in enumerate(a.labels)}
    if not any(labels.values()):
        raise SystemExit("no labels yet: fill the label column (pass/fail) in the sheets first")
    ids = set(verdicts["verdicts"])
    missing = {h: len(ids - set(lab)) for h, lab in labels.items()}
    complete = not any(missing.values()) and len(labels) >= 2
    if not complete and not a.allow_incomplete:
        raise SystemExit(f"labels incomplete ({missing} unlabelled of {len(ids)}; two sheets needed): finish them with "
                         f"`python -m evaluation.llm_judge label --sheet <sheet>`, or pass --allow-incomplete for a "
                         f"progress check (not reportable)")
    rep = kappa_report(verdicts, labels)
    rep["complete"] = complete
    rep["unlabelled"] = missing
    if not complete:
        rep["meets_target"] = False
        rep["note"] = "INCOMPLETE labels: progress check only, not a reportable kappa"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    slug = (verdicts.get("judge_model") or "judge").replace("/", "-").replace(":", "-")
    path = a.out or RESULTS / f"judge_kappa_{slug}_{stamp}.json"
    refuse_overwrite(path, a.overwrite)
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = (f"python -m evaluation.llm_judge kappa --verdicts {a.verdicts} --labels {' '.join(map(str, a.labels))}"
           + (f" --out {a.out}" if a.out else "") + (" --allow-incomplete" if a.allow_incomplete else ""))
    path.write_text(json.dumps({"command": cmd, **rep, "verdicts": str(a.verdicts), "labels": [str(p) for p in a.labels],
                                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, indent=2) + "\n")
    for k, v in rep["pairs"].items():
        print(f"{k:24} n={v['n']:3} kappa={v['kappa']} agreement={v['agreement']}")
    print(f"target kappa >= {KAPPA_TARGET}: {'met' if rep['meets_target'] else 'NOT met'} -> {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="LLM judge vs human labels (Cohen's kappa)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample", help="answer DEV questions with the agent and write blind label sheets")
    s.add_argument("--model", default="fake")
    s.add_argument("--n", type=int, default=60)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--tag", default="")
    s.add_argument("--out", type=Path, default=JUDGE_DIR)
    s.add_argument("--resume", action="store_true", help="continue an interrupted sample run (same arguments)")
    s.add_argument("--no-sheets", action="store_true", help="no label sheets (round 2: `perturb` writes them)")
    sh = sub.add_parser("sheets", help="fresh blank label sheets for an existing samples file (new attempt)")
    sh.add_argument("--samples", type=Path, required=True)
    sh.add_argument("--attempt", required=True, help="name for this attempt, e.g. r2b")
    pt = sub.add_parser("perturb", help="replace some answers by known-wrong values; writes <tag>_mixed samples + blind sheets")
    pt.add_argument("--samples", type=Path, required=True)
    pt.add_argument("--n", type=int, default=20)
    pt.add_argument("--seed", type=int, default=43)
    j = sub.add_parser("judge", help="grade the samples with the LLM judge")
    j.add_argument("--samples", type=Path, required=True)
    j.add_argument("--judge-model", default="fake")
    j.add_argument("--prompt-version", default="v1")
    j.add_argument("--out", type=Path, default=None)
    j.add_argument("--resume", action="store_true", help="continue an interrupted judge run (same arguments)")
    j.add_argument("--overwrite", action="store_true")
    k = sub.add_parser("kappa", help="judge vs human labels")
    k.add_argument("--verdicts", type=Path, required=True)
    k.add_argument("--labels", type=Path, nargs="+", required=True)
    k.add_argument("--out", type=Path, default=None)
    k.add_argument("--allow-incomplete", action="store_true", help="progress check before both sheets are done")
    k.add_argument("--overwrite", action="store_true")
    lb = sub.add_parser("label", help="label one blind sheet in the terminal (resumable)")
    lb.add_argument("--sheet", type=Path, required=True)
    a = p.parse_args(argv)
    if a.cmd == "label":
        label_sheet(a.sheet)
        return 0
    {"sample": cmd_sample, "sheets": cmd_sheets, "perturb": cmd_perturb, "judge": cmd_judge, "kappa": cmd_kappa}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
