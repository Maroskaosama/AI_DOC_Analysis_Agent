"""Learning from dev failures (C7): few-shot exemplars with Reflexion-style lessons -> prompt v2.

    python -m evaluation.exemplars                                  # from results/baseline.json (fake model)
    python -m evaluation.exemplars --from results/models_dev_ollama-qwen2.5-3b.json   # from a real model's dev run
    make exemplars [FROM=results/<dev run>.json]

How it learns (Reflexion, L07): every dev case the agent FAILED in a results file is turned into a worked
example: the question or requirement, the excerpt that holds the answer (read from the dev document), the
correct output (from the generator's ground truth), and a one-line lesson that names the mistake the scorer
saw ("answered with the start of the chunk instead of the value", "a contradicting clause was marked
satisfied"). The lessons are verbal feedback stored as memory in the prompt, not weight updates.

Writes:
- evaluation/exemplars/v2.json: the exemplars, each with its source dev case id
- agent/prompts/v2/*.md: a copy of v1 with the exemplars appended to answer.md and check_requirement.md

Rules (CLAUDE.md, plan "Leakage prevention"): only dev results and dev documents are read, any held-out case id
is refused, and tests/test_leakage.py fails if held-out text reaches v2. Judge the change on held-out only:
`make learning MODEL=...` (evaluation/learning.py) runs held-out with v1 and with v2.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evaluation" / "dataset"
PROMPTS = ROOT / "agent" / "prompts"
OUT = ROOT / "evaluation" / "exemplars"
MAX_PER_PROMPT = 3
_WORD = re.compile(r"[a-z0-9]+")


def _cases(split: str = "dev") -> dict[str, dict]:
    return {c["case_id"]: c for c in (json.loads(x) for x in (DATASET / split / "cases.jsonl").read_text().splitlines() if x.strip())}


def _doc_lines(filename: str) -> list[str]:
    from document_processing.parsers import parse_file

    path = next((DATASET / "dev" / "docs").rglob(filename))
    res = parse_file(path)
    pages = res.pages if hasattr(res, "pages") else res
    return [ln.strip() for _, text in pages for ln in text.splitlines() if ln.strip()]


def _excerpt(filename: str, needle: str | None, width: int = 1) -> str:
    lines = _doc_lines(filename)
    if needle:
        low = needle.lower()
        for i, ln in enumerate(lines):
            if low in ln.lower():
                return "\n".join(lines[max(0, i - width): i + width + 1])
    return "\n".join(lines[:3])


def _qa_lesson(row: dict, expected: dict) -> str:
    qa = row["details"].get("qa", {})
    answered = qa.get("status") == "answered"
    if answered and "answered" not in expected.get("status", ["answered"]):
        return "The excerpts did not contain the asked fact, but an answer was given anyway. Answer null when the fact is not written there."
    if not answered:
        return "The answer was left empty although an excerpt contains it. Read every excerpt line by line before answering null."
    if not qa.get("contains_ok"):
        return "The answer copied the start of the excerpt instead of the asked value. Give only the value that answers the question, copied exactly."
    return "The answer cited the wrong excerpt. Cite the excerpt that contains the value."


def qa_exemplar(case: dict, row: dict) -> dict:
    exp = case["expected_result"]
    q = case["conversation"][-1]["content"]
    file = (exp.get("citation") or {}).get("file") or (case["state"]["documents"] or [None])[0]
    if file is None:
        raise ValueError("no document")
    if "answered" in exp.get("status", []):
        value = exp["answer_contains"][0][0]
        excerpt = _excerpt(file, value)
        output = {"answer": value, "citations": ["C1"], "confidence": 0.9}
    else:
        excerpt = _excerpt(file, None)
        output = {"answer": None, "citations": [], "confidence": 0.0}
    return {"prompt": "answer", "source_case": case["case_id"], "lesson": _qa_lesson(row, exp),
            "question": q, "excerpt": excerpt, "output": output}


def _clause_for(requirement: str, contract: dict) -> str | None:
    from evaluation.generate import REQUIREMENT_TEXT

    words = set(_WORD.findall(requirement.lower()))
    key = max(REQUIREMENT_TEXT, key=lambda k: len(words & set(_WORD.findall(REQUIREMENT_TEXT[k].lower()))))
    return key if key in contract["clauses"] else None


def requirement_exemplars(case: dict, row: dict) -> list[dict]:
    from evaluation.generate import Contract, load_truth

    set_id = next(p.parent.name for p in (DATASET / "dev" / "docs").rglob(case["state"]["documents"][0]))
    contract = load_truth("dev", set_id)["contract"]
    c = Contract(**contract)
    out = []
    for r in row["details"].get("requirements", []):
        if r["got"] in r["expected"]:
            continue
        key = _clause_for(r["requirement"], contract)
        excerpt = c.clause_text(key) if key else f"Supplier: {c.supplier}\nBuyer: {c.buyer}"
        status = r["expected"][0]
        lesson = {
            "not_satisfied": "A clause with a different number or condition than the requirement contradicts it: not_satisfied, not satisfied.",
            "unclear": "No excerpt mentions the requirement, so it cannot be confirmed: unclear, never satisfied.",
            "satisfied": "The clause states exactly what the requirement asks: satisfied.",
        }[status]
        if r["got"] is None:
            lesson = "The requirement was not checked at all. Check every requirement in the list."
        out.append({"prompt": "check_requirement", "source_case": case["case_id"], "lesson": lesson,
                    "requirement": r["requirement"], "excerpt": excerpt,
                    "output": {"status": status, "evidence": ["E1"] if key else [], "reason": excerpt.split(":", 1)[-1].strip()[:160],
                               "confidence": 0.85}})
    return out


def build(results: dict) -> list[dict]:
    if results.get("split") != "dev":
        raise SystemExit(f"exemplars come from dev results only, got split={results.get('split')!r}")
    cases = _cases("dev")
    picked: dict[str, list[dict]] = {"answer": [], "check_requirement": []}
    seen_lessons: dict[str, set[str]] = {"answer": set(), "check_requirement": set()}
    for row in sorted((r for r in results["cases"] if not r["pass"]), key=lambda r: r["case_id"]):
        if not row["case_id"].startswith("DOC_"):
            raise SystemExit(f"{row['case_id']} is not a dev case; held-out never feeds exemplars")
        case = cases[row["case_id"]]
        exs = (requirement_exemplars(case, row) if case["scenario"] == "requirement_check"
               else [qa_exemplar(case, row)] if case["scenario"] == "qa" and case["state"]["documents"]
               and "empty_file" not in case["tags"] else [])
        for ex in exs:
            p = ex["prompt"]
            # one exemplar per distinct lesson first, so three examples teach three different things
            if len(picked[p]) < MAX_PER_PROMPT and ex["lesson"] not in seen_lessons[p]:
                picked[p].append(ex)
                seen_lessons[p].add(ex["lesson"])
    return picked["answer"] + picked["check_requirement"]


def render_block(exs: list[dict], prompt: str) -> str:
    exs = [e for e in exs if e["prompt"] == prompt]
    if not exs:
        return ""
    out = ["", "Lessons from earlier mistakes (worked examples on other documents; do not copy their values):"]
    for i, e in enumerate(exs, 1):
        out.append("")
        out.append(f"Lesson {i}: {e['lesson']}")
        if prompt == "answer":
            out += ["[C1]", "<<<", e["excerpt"], ">>>", f"QUESTION: {e['question']}"]
        else:
            out += [f"REQUIREMENT: {e['requirement']}", "EXCERPTS:", f"[E1] {e['excerpt']}"]
        out.append(json.dumps(e["output"], ensure_ascii=False))
    return "\n".join(out) + "\n"


def write_v2(exs: list[dict], version: str = "v2", source: str = "") -> Path:
    src, dst = PROMPTS / "v1", PROMPTS / version
    dst.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.glob("*.md")):
        text = f.read_text()
        block = render_block(exs, f.stem)
        (dst / f.name).write_text(text.rstrip("\n") + "\n" + block if block else text)
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"version": version, "built_from": source, "max_per_prompt": MAX_PER_PROMPT, "exemplars": exs}
    (OUT / f"{version}.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return dst


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build prompt v2 exemplars from dev failures")
    p.add_argument("--from", dest="src", type=Path, default=ROOT / "results" / "baseline.json")
    p.add_argument("--version", default="", help="prompt folder to create (default: the next free one, e.g. v3)")
    p.add_argument("--overwrite", action="store_true", help="allow rebuilding an existing prompt version")
    a = p.parse_args(argv)
    # Results depend on every committed prompt version, so a rebuild goes to a new folder (CLAUDE.md: version prompts).
    if not a.version:
        n = 2
        while (PROMPTS / f"v{n}").exists():
            n += 1
        a.version = f"v{n}"
    if (PROMPTS / a.version).exists() and not a.overwrite:
        raise SystemExit(f"agent/prompts/{a.version} already exists and results depend on it; "
                         f"omit --version to create the next free one, or pass --overwrite on purpose")
    results = json.loads(a.src.read_text())
    exs = build(results)
    src = str(a.src.resolve().relative_to(ROOT) if a.src.resolve().is_relative_to(ROOT) else a.src)
    dst = write_v2(exs, a.version, f"{src} (model {results.get('model')}, commit {results.get('git', {}).get('commit')})")
    for e in exs:
        print(f"{e['prompt']:18} {e['source_case']}  {e['lesson']}")
    rel = lambda x: x.relative_to(ROOT) if x.resolve().is_relative_to(ROOT) else x  # noqa: E731
    print(f"{len(exs)} exemplars -> {rel(dst)}, {rel(OUT / (a.version + '.json'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
