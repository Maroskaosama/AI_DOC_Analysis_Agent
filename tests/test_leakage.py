"""Task B5 (C9): held-out cases never feed prompts or exemplars (CLAUDE.md rules; plan, Leakage prevention)."""
import json

from evaluation import leakage


def test_heldout_fingerprints_cover_questions_files_and_ids():
    prints = leakage.fingerprints()
    held = [json.loads(x) for x in (leakage.DATASET / "heldout" / "cases.jsonl").read_text().splitlines()]
    assert len(held) == 20
    questions = {c["conversation"][-1]["content"] for c in held}
    # Requirement-check requests are built from shared templates and may repeat dev text; every other
    # held-out question must be fingerprinted.
    own = {q for q in questions if not q.startswith("Check these requirements")}
    assert own <= prints
    assert any(p.startswith("inv_h") for p in prints) and any(p.startswith("HO_") for p in prints)
    assert any(p.startswith("INV-") for p in prints) and any(p.startswith("SA-") for p in prints)


def test_no_heldout_text_in_prompts_or_exemplars():
    hits = leakage.scan()
    assert hits == [], f"held-out text found: {hits[:5]}"


def test_the_check_catches_a_planted_leak(tmp_path):
    """The scanner is real: a prompt that quotes a held-out question is caught."""
    held = [json.loads(x) for x in (leakage.DATASET / "heldout" / "cases.jsonl").read_text().splitlines()]
    question = next(c["conversation"][-1]["content"] for c in held if c["scenario"] == "qa")
    (tmp_path / "answer.md").write_text(f"Example:\nQUESTION: {question.upper()}\n")
    assert leakage.scan((tmp_path,)) == [(str(tmp_path / "answer.md"), question)]


def test_exemplars_come_from_dev_cases_only():
    folder = leakage.ROOT / "evaluation" / "exemplars"
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:
        data = json.loads(f.read_text())
        for ex in data.get("exemplars", []):
            assert ex["source_case"].startswith("DOC_"), (f.name, ex["source_case"])
