"""M7 automated analysis (C9): provenance and judge-vs-rubric check, no model needed."""
from evaluation.llm_judge import NOT_IN_DOCUMENT, build_questions
from scripts.m7_judge_analysis import analyse


def _samples():
    out = []
    for q in build_questions(60, 42):
        ok = q["reference"] != NOT_IN_DOCUMENT
        out.append({**q, "answer": q["reference"] if ok else None, "status": "answered" if ok else "not_found",
                    "infra_failure": False, "evidence": [f"Total: {q['reference']}"] if ok else [],
                    "citations": [f"{q['doc']} p.1"] if ok else [], "model": "m"})
    return out


def _verdicts(samples, flip=()):
    v = {s["sample_id"]: {"verdict": "fail" if s["sample_id"] in flip else "pass", "reason": "", "tokens": 1}
         for s in samples}
    return {"judge_model": "j", "answer_model": "m", "judge_prompt": "v1", "parse_errors": 0, "verdicts": v,
            "pass_rate": round(sum(x["verdict"] == "pass" for x in v.values()) / len(v), 4)}


def test_provenance_and_full_agreement():
    s = _samples()
    r = analyse(s, _verdicts(s), 42, full_pages=False)
    assert r["provenance"]["matches_build_questions"]
    assert r["llm_vs_rubric_as_code"]["agreement"] == 1.0
    assert r["verdicts_file"]["pass_rate_recomputed"] == r["verdicts_file"]["pass_rate_file"] == 1.0


def test_disagreements_are_listed_and_tampered_items_flagged():
    s = _samples()
    r = analyse(s, _verdicts(s, flip={"J001"}), 42, full_pages=False)
    assert [d["sample_id"] for d in r["llm_vs_rubric_as_code"]["disagreements"]] == ["J001"]
    s[0] = {**s[0], "question": "something else"}
    assert analyse(s, _verdicts(s), 42, full_pages=False)["provenance"]["mismatched_ids"] == ["J001"]
