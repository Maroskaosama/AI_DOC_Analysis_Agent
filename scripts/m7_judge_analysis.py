"""M7 (C9) automated part: verify the judge samples and verdicts and compare the LLM judge with the rubric as code.

    python -m scripts.m7_judge_analysis evaluation/judge/samples_<tag>.jsonl evaluation/judge/verdicts_<tag>.json

Writes results/judge_automated_<tag>.json (refuses to overwrite). Deterministic, no model.

Checks:
- provenance: the 60 questions, references and sample ids equal `build_questions(60, seed)` from the DEV documents
  (so no held-out document and no hand-picked item is in the set);
- the verdicts file: one verdict per sample, its pass rate and parse errors recomputed;
- the answers: answered / not found / infrastructure failures, by field kind;
- the full cited page: whether each answer gives the reference value and the value is on the page the answer
  cites (the samples, and so the judge and the label sheets, see only the first 300 characters of each cited
  chunk, because `graph.report` stores citation text cut to 300 characters);
- the LLM judge against `rule_judge` (the same rubric written as code, `prompt_v1.md`): agreement, Cohen's kappa
  and every disagreement. This is a consistency check of the judge against its own rubric. It is **not** the C9
  kappa, which needs the two students' independent labels (`python -m evaluation.llm_judge kappa ...`).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from evaluation.llm_judge import NOT_IN_DOCUMENT, QUESTIONS, build_questions, cohen_kappa, rule_judge

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


DEV_DOCS = ROOT / "evaluation" / "dataset" / "dev" / "docs"


def _page_text(filename: str, page: int, cache: dict) -> str:
    from document_processing import parsers as P

    if filename not in cache:
        path = next(DEV_DOCS.rglob(filename))
        pages = (P.parse_pdf(path, 20).pages if filename.endswith(".pdf") else
                 P.parse_docx(path, 20) if filename.endswith(".docx") else P.parse_xlsx(path, 20))
        cache[filename] = dict(pages)
    return cache[filename].get(page, "")


def cited_page_check(samples: list[dict]) -> dict:
    """Answerable items: reference value in the answer and on a cited page (full page text, not the 300-char clip)."""
    from evaluation.llm_judge import _norm

    cache: dict = {}
    rows = {}
    for s in samples:
        if s["reference"] == NOT_IN_DOCUMENT:
            rows[s["sample_id"]] = "pass" if not s.get("answer") else "fail"
            continue
        correct = any(_norm(f) in _norm(s.get("answer") or "") for f in s["forms"])
        on_page = False
        for c in s.get("citations", []):
            m = re.match(r"(.+?) p\.(\d+)", c)
            if m:
                on_page |= any(_norm(f) in _norm(_page_text(m.group(1), int(m.group(2)), cache)) for f in s["forms"])
        rows[s["sample_id"]] = "pass" if correct and on_page else "fail"
    clipped = [s["sample_id"] for s in samples if s.get("evidence") and s["reference"] != NOT_IN_DOCUMENT
               and not any(f.replace(",", "") in " ".join(s["evidence"]).replace(",", "") for f in s["forms"])]
    return {"verdicts": rows, "pass_rate": round(sum(v == "pass" for v in rows.values()) / len(rows), 4),
            "value_outside_the_300_char_evidence": clipped,
            "evidence_at_300_chars": sum(any(len(e) >= 300 for e in s.get("evidence", [])) for s in samples)}


def analyse(samples: list[dict], verdicts: dict, seed: int, full_pages: bool = True) -> dict:
    expected = build_questions(len(samples), seed)
    keys = ("sample_id", "doc", "question", "reference", "forms")
    mismatched = [s["sample_id"] for s, e in zip(samples, expected) if any(s.get(k) != e.get(k) for k in keys)]
    v = verdicts["verdicts"]
    ids = [s["sample_id"] for s in samples]
    kind = lambda s: "unanswerable" if s["reference"] == NOT_IN_DOCUMENT else QUESTIONS[s["field"]][1]  # noqa: E731
    by_kind: dict[str, Counter] = {}
    rows, llm, rule = [], [], []
    for s in samples:
        r = rule_judge(s)
        j = v[s["sample_id"]]
        llm.append(j["verdict"])
        rule.append(r["verdict"])
        by_kind.setdefault(kind(s), Counter())[j["verdict"]] += 1
        if j["verdict"] != r["verdict"]:
            rows.append({"sample_id": s["sample_id"], "field": s["field"], "question": s["question"],
                         "reference": s["reference"], "answer": s["answer"], "status": s["status"],
                         "llm_judge": j["verdict"], "llm_reason": j["reason"], "rule_judge": r["verdict"],
                         "rule_reason": r["reason"]})
    n = len(samples)
    result = {
        "provenance": {"n_samples": n, "seed": seed, "matches_build_questions": not mismatched,
                       "mismatched_ids": mismatched, "split": "dev",
                       "answer_models": sorted({s.get("model") for s in samples})},
        "answers": {"status": dict(Counter(s["status"] for s in samples)),
                    "infra_failures": sum(bool(s.get("infra_failure")) for s in samples),
                    "unanswerable_questions": sum(s["reference"] == NOT_IN_DOCUMENT for s in samples)},
        "verdicts_file": {"judge_model": verdicts["judge_model"], "answer_model": verdicts["answer_model"],
                          "judge_prompt": verdicts["judge_prompt"], "one_per_sample": sorted(v) == sorted(ids),
                          "pass_rate_file": verdicts["pass_rate"],
                          "pass_rate_recomputed": round(sum(x == "pass" for x in llm) / n, 4),
                          "parse_errors": verdicts["parse_errors"],
                          "judge_tokens_mean": round(sum(v[i].get("tokens", 0) for i in ids) / n, 1)},
        "llm_judge_by_kind": {k: dict(c) for k, c in sorted(by_kind.items())},
        "llm_vs_rubric_as_code": {"note": "consistency check against prompt_v1 written as code; NOT the human kappa",
                                  "agreement": round(sum(a == b for a, b in zip(llm, rule)) / n, 4),
                                  "kappa": cohen_kappa(llm, rule),
                                  "rule_pass_rate": round(sum(x == "pass" for x in rule) / n, 4),
                                  "llm_pass_rule_fail": sum(a == "pass" and b == "fail" for a, b in zip(llm, rule)),
                                  "llm_fail_rule_pass": sum(a == "fail" and b == "pass" for a, b in zip(llm, rule)),
                                  "disagreements": rows},
        "cited_page_check": None,
        "human_labels": "pending: both students' sheets are needed before any kappa is reported (C9 target 0.6)",
    }
    if full_pages:
        page = cited_page_check(samples)
        page["llm_judge_agreement"] = round(sum(v[i]["verdict"] == page["verdicts"][i] for i in ids) / n, 4)
        page["llm_judge_kappa"] = cohen_kappa(llm, [page["verdicts"][i] for i in ids])
        page["llm_fail_page_pass"] = sorted(i for i in ids if v[i]["verdict"] == "fail" and page["verdicts"][i] == "pass")
        page["llm_pass_page_fail"] = sorted(i for i in ids if v[i]["verdict"] == "pass" and page["verdicts"][i] == "fail")
        result["cited_page_check"] = page
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="M7 automated judge analysis")
    p.add_argument("samples", type=Path)
    p.add_argument("verdicts", type=Path)
    a = p.parse_args(argv)
    samples = [json.loads(line) for line in a.samples.read_text().splitlines() if line.strip()]
    verdicts = json.loads(a.verdicts.read_text())
    m = re.search(r"seed(\d+)", a.samples.name)
    seed = int(m.group(1)) if m else 42
    tag = a.samples.stem.removeprefix("samples_")
    out = RESULTS / f"judge_automated_{tag}.json"
    if out.exists():
        raise SystemExit(f"{out} already exists; results are never overwritten.")
    res = {"kind": "analysis", "command": "python -m scripts.m7_judge_analysis " + " ".join(sys.argv[1:] if argv is None else argv),
           "samples": str(a.samples), "verdicts": str(a.verdicts), **analyse(samples, verdicts, seed)}
    out.write_text(json.dumps(res, indent=2) + "\n")
    c = res["llm_vs_rubric_as_code"]
    print(f"wrote {out}\nprovenance ok: {res['provenance']['matches_build_questions']}; judge pass rate "
          f"{res['verdicts_file']['pass_rate_recomputed']} (file {res['verdicts_file']['pass_rate_file']}); "
          f"rubric-as-code {c['rule_pass_rate']}; agreement {c['agreement']}, kappa {c['kappa']} (not the human kappa)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
