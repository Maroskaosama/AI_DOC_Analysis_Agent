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
