"""M7 follow-up study: fixed plan, no overlap, same information for judge and raters, sealed labels, metrics."""
import json
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from evaluation import judge_followup as F
from evaluation.llm_judge import NOT_IN_DOCUMENT


@pytest.fixture(scope="module")
def plan():
    return F.build_plan()


@pytest.fixture(scope="module")
def items(plan):
    """A perfect agent: the reference value from the page that holds it, or not found."""
    out = []
    for q in plan:
        pages = [n for n, t in F.doc_pages(q["doc"]).items() if any(F._in(f, t) for f in q["forms"])]
        out.append(F.finish_item(q, q["forms"][0] if q["forms"] else None, pages[:1]))
    return out


def sheet(items, plan, rater="1", name="R1", flip=(), **over):
    by_id = {q["id"]: q for q in plan}
    labels, start = {}, datetime(2026, 12, 23, 9, 0, 0, 123000, tzinfo=timezone.utc)
    rng, at = random.Random(1), [start]
    for _ in items:
        at.append(at[-1] + timedelta(milliseconds=rng.randint(9_000, 60_000)))
    stamp = [t.isoformat(timespec="milliseconds").replace("+00:00", "Z") for t in at]
    for n, i in enumerate(items):
        lab = F.expected_label(by_id[i["id"]], i)
        if i["id"] in flip:
            lab = "pass" if lab == "fail" else "fail"
        labels[i["id"]] = {"label": lab, "sha": i["item_sha256"], "note": "", "at": stamp[n]}
    return {"rater": rater, "name": name, "protocol_sha256": F.protocol_sha(), "labels": labels,
            "started_at": stamp[0], "exported_at": stamp[-1],
            "declarations": {k: True for k in F.DECLARATIONS}, **over}


@pytest.fixture
def run_dir(tmp_path, plan, items):
    (tmp_path / "items.json").write_text(json.dumps({"items": items}))
    (tmp_path / "KEY_do_not_open_before_sealing.json").write_text(
        json.dumps({"kind": "simulated", "key": {q["id"]: q for q in plan}}))
    return tmp_path


def put(folder, name, d):
    p = folder / name
    p.write_text(json.dumps(d))
    return str(p)


def seal(folder, *labels, rejected=()):
    F.main(["seal", "--dir", str(folder), "--labels", *labels, *(["--rejected", *rejected] if rejected else [])])


def test_plan_is_fixed_and_matches_the_protocol(plan):
    quota = F.protocol()["sample"]
    assert plan == F.build_plan() and len(plan) == 80
    for cls in F.AGENT_CLASSES + F.WRONG_CLASSES:
        assert sum(q["class"] == cls for q in plan) == quota[cls]
    assert len({(q["doc"], q["field"]) for q in plan}) == 80


def test_no_question_was_evaluated_before(plan):
    used = F.used_questions()
    assert len(used) > 120
    assert not [q["id"] for q in plan if (q["doc"], q["field"]) in used]
    old = "".join((F.JUDGE_DIR / f"samples_ollama-qwen2.5-3b_seed{s}.jsonl").read_text() for s in (42, 43))
    old += (F.DEV_DOCS.parent / "cases.jsonl").read_text()
    assert not [q["id"] for q in plan if q["question"] in old]


def test_planted_answers_are_wrong_and_agent_answers_right(plan, items):
    for q, i in zip(plan, items):
        assert F.expected_label(q, i) == ("fail" if q["class"] in F.WRONG_CLASSES else "pass"), q["id"]
        if q["class"] in F.WRONG_CLASSES and i["answer"] != F.NOT_FOUND_TEXT:
            assert i["cited_pages"], "an uncited value would give the class away"
            assert not any(F._in(f, i["answer"]) for f in q["forms"]), q["id"]
        if q["reference"] == NOT_IN_DOCUMENT:
            pattern = next(u[2] for u in F.UNANSWERABLE if u[0] == q["field"])
            assert not re.search(pattern, " ".join(i["pages"].values()), re.I)


def test_judge_and_raters_get_the_same_complete_information(items):
    page = F.rater_page("1", items)
    shown = {x["id"]: x["text"] for x in json.loads(re.search(r"ITEMS=(\[.*\]);\n", page).group(1))}
    for i in items:
        assert shown[i["id"]] in F.judge_prompt(i)
        for text in F.doc_pages(i["document"]).values():
            assert text.strip() in shown[i["id"]]  # complete pages, no 300-character cut
    rubric = (F.HOME / "rubric.md").read_text()
    assert rubric in F.judge_prompt(items[0]) and "Case 1. The reference is NOT IN DOCUMENT" in page
    assert not any(c in page for c in F.AGENT_CLASSES + F.WRONG_CLASSES) and "wrong_value" not in page


def test_original_results_are_untouched():
    d = json.loads((F.ROOT / "results/judge_kappa_analysis_ollama-qwen2.5-3b_seed43_mixed_v2_r2c_final.json").read_text())
    assert [d["pairs"][f"judge_vs_human_{h}"]["kappa"] for h in "AB"] == [0.4753, 0.449]
    assert not F.OUT_DIR.name.startswith("judge_kappa")  # verify_submission reads C9 from results/judge_kappa_*.json


def test_diagnose_reproduces_the_seventeen_false_negatives():
    d = F.diagnose()
    assert d["false_negatives"] == 17 and d["false_positives"] == 0
    assert d["by_cause"] == {"correct_not_found": 5, "value_cut_off_at_300_chars": 8, "value_visible_to_judge": 4}
    assert all(r["value_on_full_cited_page"] is not False for r in d["items"])


def test_sheets_that_break_the_protocol_are_refused(run_dir, plan, items):
    good = put(run_dir, "a.json", sheet(items, plan))
    wrong = [q["id"] for q in plan if q["class"] in F.WRONG_CLASSES]
    no_ai = sheet(items, plan, "2", "R2")
    no_ai["declarations"]["no_ai"] = False
    other_text = sheet(items, plan, "2", "R2")
    other_text["labels"]["F001"]["sha"] = "x"
    for bad, why in ((no_ai, "no_ai"), (other_text, "item text differs"), (sheet(items, plan, "2", " r1 "), "different person"),
                     (sheet(items, plan, "2", "R2", flip=wrong[:4]), "rejected")):
        with pytest.raises(SystemExit, match=why):
            seal(run_dir, good, put(run_dir, "b.json", bad))
    assert not (run_dir / "sealed.json").exists()
    seal(run_dir, good, put(run_dir, "c.json", sheet(items, plan, "spare", "R3", flip=wrong[:3])),
         rejected=[put(run_dir, "b.json", sheet(items, plan, "2", "R2", flip=wrong[:4]))])
    assert [s["role"] for s in json.loads((run_dir / "sealed.json").read_text())["sheets"]] == ["scored", "scored", "rejected"]


def test_judge_needs_sealed_unchanged_labels(run_dir, plan, items):
    with pytest.raises(SystemExit, match="sealed.json is missing"):
        F.main(["judge", "--dir", str(run_dir), "--fake"])
    seal(run_dir, put(run_dir, "a.json", sheet(items, plan)), put(run_dir, "b.json", sheet(items, plan, "2", "R2")))
    f = run_dir / "labels" / "rater_1.json"
    f.write_text(f.read_text().replace('"pass"', '"fail"', 1))
    with pytest.raises(SystemExit, match="changed after sealing"):
        F.main(["judge", "--dir", str(run_dir), "--fake"])


def test_analysis_counts_errors_and_invalid_output(run_dir, plan, items):
    good = [q["id"] for q in plan if q["class"] == "agent_answer"]
    wrong = [q["id"] for q in plan if q["class"] in F.WRONG_CLASSES]
    seal(run_dir, put(run_dir, "a.json", sheet(items, plan)),
         put(run_dir, "b.json", sheet(items, plan, "2", "R2", flip=good[:1])))
    truth = {q["id"]: F.expected_label(q, i) for q, i in zip(plan, items)}
    verdicts = {k: {"verdict": v, "invalid": False} for k, v in truth.items()}
    for k in good[1:4]:
        verdicts[k]["verdict"] = "fail"
    for k in wrong[:2]:
        verdicts[k]["verdict"] = "pass"
    verdicts[wrong[5]]["invalid"] = True
    put(run_dir, "verdicts.json", {"kind": "experiment", "protocol_sha256": F.protocol_sha(), "created_at": "2999-01-01",
                                   "model": "m", "model_digest": None, "verdicts": verdicts})
    r = F.analyse(run_dir)
    one = r["judge_vs_raters"]["judge_vs_rater_1"]
    assert one["false_negatives"]["items"] == sorted(good[1:4]) and one["false_positives"]["items"] == sorted(wrong[:2])
    assert one["confusion_rows_judge_columns_human"] == {"pass": {"pass": 45, "fail": 2}, "fail": {"pass": 3, "fail": 30}}
    assert one["kappa"] == 0.8705 and one["kappa_ci95"][0] < 0.8705 < one["kappa_ci95"][1]
    assert r["judge_vs_consensus"]["excluded_items"] == good[:1] and r["judge_vs_consensus"]["n"] == 79
    assert r["min_judge_kappa"] == r["judge_vs_raters"]["judge_vs_rater_2"]["kappa"] and r["meets_target"]
    strict = r["invalid_judge_outputs"]
    assert strict["items"] == [wrong[5]] and strict["kappa_if_counted_as_disagreement"]["rater_1"] < one["kappa"]


def test_verdict_parsing():
    assert F.parse_verdict('{"reason": "ok", "verdict": "PASS"}')["verdict"] == "pass"
    bad = F.parse_verdict('{"reason": "ok"}')
    assert bad["verdict"] == "fail" and bad["invalid"]


def test_colab_notebook_uses_the_fixed_protocol():
    nb = json.loads((F.ROOT / "docs/experiments/m7_followup_colab.ipynb").read_text(encoding="utf-8"))
    cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    for i, src in enumerate(cells, 1):
        compile(src, f"cell {i}", "exec")
        assert src.startswith(f"#@title {i}. ")
    p = F.protocol()
    assert F.protocol_sha() in cells[0] and p["runtime_freeze_commit"] in cells[0]
    assert all(p[k]["model"].removeprefix("ollama/") in cells[0] for k in ("agent", "judge"))


def test_label_times_must_look_like_clicks(run_dir, plan, items):
    good = sheet(items, plan)
    assert F.timing(good, "2026-12-23T08:59:00+00:00")["problems"] == []
    assert "80 labels are older" in F.timing(good, "2026-12-24T00:00:00+00:00")["problems"][0]
    same = sheet(items, plan)
    for v in same["labels"].values():
        v["at"] = same["started_at"]
    every_second = sheet(items, plan)
    for n, v in enumerate(every_second["labels"].values()):
        v["at"] = f"2026-12-23T09:{n // 60:02d}:{n % 60:02d}.000Z"
    assert "only 1 different times" in F.timing(same)["problems"][0]
    assert any("exactly 1 s apart" in p for p in F.timing(every_second)["problems"])
    del good["labels"]["F001"]["at"]
    assert "missing" in F.timing(good)["problems"][0]
    with pytest.raises(SystemExit, match="different times"):
        seal(run_dir, put(run_dir, "a.json", sheet(items, plan, "2", "R2")), put(run_dir, "b.json", same))


def test_retrospective_agreement_is_separate_and_gives_nothing_away(run_dir, plan, items):
    from evaluation import judge_retrospective as R
    wrong = [q["id"] for q in plan if q["class"] in F.WRONG_CLASSES]
    a, b = (Path(put(run_dir, f"{n}.json", sheet(items, plan, n, f"Rater {n}"))) for n in "12")
    truth = {q["id"]: F.expected_label(q, i) for q, i in zip(plan, items)}
    verdicts = {k: {"verdict": "pass" if k in wrong[:4] else v, "invalid": False} for k, v in truth.items()}
    stored = {"kind": "experiment", "protocol_sha256": F.protocol_sha(), "created_at": "2026-12-22T22:32:15+00:00",
              "model": "m", "model_digest": None, "verdicts": verdicts}
    put(run_dir, "verdicts.json", stored)
    r = R.evaluate(run_dir, [a, b])
    assert r["min_judge_kappa"] == 0.8936 and r["numerical_threshold_reached"] and r["pre_registered"] is False
    assert r["judge_vs_consensus"]["false_positives"] == {"n": 4, "of_human_fails": 32, "rate": 0.125}
    text = json.dumps(r)
    assert not re.search(r"F\d{3}", text) and "Rater 1" not in text and "meets_target" not in text
    again = Path(put(run_dir, "c.json", sheet(items, plan, "2", "Someone Else")))
    assert R.evaluate(run_dir, [a, b], again)["other_export"]["same_labels_and_times"]
    put(run_dir, "verdicts.json", stored | {"created_at": "2026-12-24T00:00:00+00:00"})
    with pytest.raises(SystemExit, match="before the judge ran"):
        R.evaluate(run_dir, [a, b])


def test_committed_retrospective_kappa_follows_from_its_counts():
    from evaluation.judge_retrospective import plain_kappa
    r = json.loads((F.OUT_DIR / "retrospective_agreement_seed44.json").read_text(encoding="utf-8"))
    for name in ("judge_vs_rater_1", "judge_vs_rater_2", "judge_vs_consensus", "rater_vs_rater"):
        cells = [(j, h) for j, row in r[name]["confusion_rows_judge_columns_human"].items() for h, n in row.items() for _ in range(n)]
        assert plain_kappa([j for j, _ in cells], [h for _, h in cells]) == r[name]["kappa"]
    assert r["pre_registered"] is False and "not the pre-registered result" in r["status"]
