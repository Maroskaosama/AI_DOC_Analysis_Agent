"""M7 kappa analysis: confusion matrices and the constant-label cases of Cohen's kappa."""
from scripts.m7_kappa_analysis import confusion, pair_stats


def test_constant_human_gives_zero_kappa_for_any_varied_judge():
    human = ["pass"] * 60
    for fails in (1, 9, 30):
        judge = ["fail"] * fails + ["pass"] * (60 - fails)
        s = pair_stats(judge, human)
        assert s["kappa"] == 0.0 and s["kappa_defined"] and s["constant_raters"] == ["second"]
        assert s["agreement"] == round((60 - fails) / 60, 4)


def test_two_constant_raters_kappa_undefined_but_tool_reports_one():
    s = pair_stats(["pass"] * 10, ["pass"] * 10)
    assert s["kappa"] is None and not s["kappa_defined"] and s["kappa_tool_value"] == 1.0
    assert s["supplementary_not_decision"]["pabak"] == 1.0


def test_confusion_rows_first_rater():
    m = confusion(["pass", "fail", "fail", "pass"], ["pass", "pass", "fail", "pass"])
    assert m == {"pass": {"pass": 2, "fail": 0}, "fail": {"pass": 1, "fail": 1}}


def test_varied_raters_match_textbook_kappa():
    a = ["pass"] * 20 + ["fail"] * 5 + ["pass"] * 10 + ["fail"] * 15
    b = ["pass"] * 20 + ["pass"] * 5 + ["fail"] * 10 + ["fail"] * 15
    s = pair_stats(a, b)  # po = 0.7, pe = 0.6*0.5 + 0.4*0.5 = 0.5
    assert s["agreement"] == 0.7 and s["kappa"] == 0.4 and s["kappa_tool_value"] == 0.4


def _samples():
    base = {"evidence": ["INVOICE INV-1\nBuyer: Pharos University\nTotal: 100.00 EGP"], "citations": ["x p.1"]}
    rows = [{**base, "sample_id": f"J{i:03d}", "doc": "inv_01.pdf", "field": "buyer", "question": "Who is the buyer?",
             "reference": "Pharos University", "forms": ["Pharos University"], "answer": "Pharos University",
             "status": "answered"} for i in range(1, 9)]
    rows.append({**base, "sample_id": "J009", "doc": "inv_01.pdf", "field": None, "question": "Who signed inv_01.pdf?",
                 "reference": "NOT IN DOCUMENT", "forms": [], "answer": None, "status": "not_found"})
    return rows


def test_perturb_is_seeded_wrong_and_blind(tmp_path):
    from evaluation import llm_judge as J

    s = _samples()
    a, b = J.perturb_samples(s, 4, 43), J.perturb_samples(s, 4, 43)
    assert a == b and sum(x["perturbed"] for x in a) == 4
    for x in a:
        if x["perturbed"]:
            assert J.rule_judge(x)["verdict"] == "fail" and x["answer"] != x["original_answer"]
            assert x["evidence"] == s[0]["evidence"]
        else:
            assert x["answer"] == next(o for o in s if o["sample_id"] == x["sample_id"])["answer"]
    sheet = tmp_path / "x.csv"
    J.write_label_sheet(sheet, a)
    head = sheet.read_text().splitlines()[0]
    assert "perturbed" not in head and "original" not in head


def test_perturb_command_never_replaces(tmp_path):
    import json

    import pytest

    from evaluation import llm_judge as J

    src = tmp_path / "samples_m_seed43.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in _samples()))
    J.main(["perturb", "--samples", str(src), "--n", "3"])
    assert (tmp_path / "samples_m_seed43_mixed.jsonl").exists()
    assert (tmp_path / "labels" / "m_seed43_mixed_A.csv").exists() and (tmp_path / "labels" / "m_seed43_mixed_B.csv").exists()
    with pytest.raises(SystemExit):
        J.main(["perturb", "--samples", str(src), "--n", "3"])


def test_kappa_and_analysis_store_their_command(tmp_path):
    import json

    from evaluation import llm_judge as J
    from scripts import m7_kappa_analysis as M

    s = _samples()
    src = tmp_path / "samples_m_seed43.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in s))
    v = tmp_path / "verdicts.json"
    v.write_text(json.dumps({"judge_model": "fake", "verdicts": {r["sample_id"]: J.rule_judge(r) for r in s}}))
    sheets = []
    for who in "AB":
        sh = tmp_path / f"{who}.csv"
        J.write_label_sheet(sh, s)
        rows = J.read_sheet(sh)
        J.write_sheet(sh, [{**r, "label": "pass"} for r in rows])
        sheets.append(str(sh))
    out = tmp_path / "k.json"
    J.main(["kappa", "--verdicts", str(v), "--labels", *sheets, "--out", str(out)])
    assert json.loads(out.read_text())["command"].startswith("python -m evaluation.llm_judge kappa --verdicts ")
    out2 = tmp_path / "a.json"
    M.main(["--samples", str(src), "--verdicts", str(v), "--labels", *sheets, "--out", str(out2)])
    assert json.loads(out2.read_text())["command"].startswith("python -m scripts.m7_kappa_analysis --samples ")


def test_sheets_writes_new_blank_attempt_and_never_replaces(tmp_path):
    import json

    import pytest

    from evaluation import llm_judge as J

    src = tmp_path / "samples_m_seed43_mixed.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in J.perturb_samples(_samples(), 3, 43)))
    J.main(["sheets", "--samples", str(src), "--attempt", "r2b"])
    a = tmp_path / "labels" / "m_seed43_mixed_r2b_A.csv"
    assert a.exists() and all(not r["label"] for r in J.read_sheet(a))
    with pytest.raises(SystemExit):
        J.main(["sheets", "--samples", str(src), "--attempt", "r2b"])


def test_all_pass_sheets_on_a_mixed_sample_are_rejected(tmp_path):
    import json

    from evaluation import llm_judge as J
    from scripts.m7_kappa_analysis import analyse

    mixed = J.perturb_samples(_samples(), 4, 43)
    src = tmp_path / "samples_m_mixed.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in mixed))
    v = tmp_path / "verdicts.json"
    v.write_text(json.dumps({"verdicts": {r["sample_id"]: J.rule_judge(r) for r in mixed}}))
    sheets = []
    for who in "AB":
        sh = tmp_path / f"{who}.csv"
        J.write_label_sheet(sh, mixed)
        J.write_sheet(sh, [{**r, "label": "pass"} for r in J.read_sheet(sh)])
        sheets.append(sh)
    r = analyse(src, v, sheets)
    assert r["status"].startswith("rejected") and not r["meets_target"]
    assert r["acceptance_check"]["human_A"] == {"known_wrong_failed": 0, "accepted": False}
    assert r["known_wrong_answers"]["failed_by"]["judge"] == 4
