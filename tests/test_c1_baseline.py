import json

import pytest

from evaluation import c1_baseline


def test_committed_sheet_reproduces_the_reported_c1_numbers():
    rep = c1_baseline.score(c1_baseline.read(c1_baseline.SHEET))
    assert rep["kind"] == "human" and rep["n_testers"] == 4
    assert (rep["differences_found"], rep["differences_expected"], rep["false_alarms"]) == (20, 20, 2)
    assert rep["recall"] == 1.0 and rep["precision"] == 0.9091 and rep["f1"] == 0.9524
    assert rep["median_minutes_per_task"] == 3 and rep["task_a"]["median_minutes"] == 3 and rep["task_b"]["median_minutes"] == 3


def test_refuses_bad_rows_and_overwrite(tmp_path):
    bad = tmp_path / "s.csv"
    bad.write_text(",".join(c1_baseline.FIELDS) + "\nAlice,x,3,4,3,2,0,No\n")
    with pytest.raises(SystemExit):
        c1_baseline.read(bad)
    out = tmp_path / "r.json"
    c1_baseline.main(["--out", str(out)])
    d = json.loads(out.read_text())
    assert d["recall"] == 1.0 and d["command"] == "python -m evaluation.c1_baseline"
    with pytest.raises(SystemExit):
        c1_baseline.main(["--out", str(out)])
