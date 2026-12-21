"""Task B8: a brand-new case is generated and scored live, and the scorer really fails a wrong expectation."""
import json
import shutil

import pytest

from agent import graph
from evaluation import new_case, run_case


@pytest.fixture(autouse=True)
def restore_graph(monkeypatch):
    monkeypatch.setattr(graph, "_MCP_SERVER", None)   # run_case.configure sets it; restored after the test
    monkeypatch.setattr(graph, "_GRAPH", None)


def test_same_seed_gives_the_same_case_and_files(tmp_path):
    a = new_case.make_case("invoice_comparison", ["quantity_mismatch"], 4242, tmp_path / "a")
    b = new_case.make_case("invoice_comparison", ["quantity_mismatch"], 4242, tmp_path / "b")
    assert a.read_text() == b.read_text()
    for f in a.parent.iterdir():
        assert f.read_bytes() == (b.parent / f.name).read_bytes()


@pytest.mark.parametrize("scenario,defects", [
    ("invoice_comparison", ["quantity_mismatch", "unit_price_mismatch"]),
    ("invoice_comparison", ["receipt_quantity_mismatch", "merged"]),
    ("extraction", ["arithmetic_error"]),
    ("requirement_check", ["missing_clause"]),
])
def test_a_generated_unseen_case_passes_with_the_fake_model(tmp_path, capsys, scenario, defects):
    path = new_case.make_case(scenario, defects, 777, tmp_path / "unseen")
    case = json.loads(path.read_text())
    assert case["case_id"] == "UNSEEN_777" and case["split"] == "unseen"
    assert run_case.main([str(path), "--model", "fake", "--out", str(tmp_path / "results"), "--strict"]) == 0
    out = capsys.readouterr().out
    assert out.rstrip().splitlines()[-2] == "PASS" and "tool recall 1.00" in out
    (saved,) = (tmp_path / "results").glob("unseen_UNSEEN_777_fake_*.json")
    saved_run = json.loads(saved.read_text())
    assert saved_run["result"]["pass"]
    assert saved_run["command"].startswith(f"python -m evaluation.run_case {path} --model fake")


def test_a_hand_written_case_with_a_wrong_expectation_fails(tmp_path, capsys):
    src = new_case.make_case("invoice_comparison", ["quantity_mismatch"], 778, tmp_path / "gen")
    hand = tmp_path / "hand"
    hand.mkdir()
    case = json.loads(src.read_text())
    for name in case["state"]["documents"]:
        shutil.copy(src.parent / name, hand / name)
    case.update(case_id="HAND_1", expected_result={**case["expected_result"], "findings": ["supplier_mismatch"],
                                                   "fields": {}})
    (hand / "case.json").write_text(json.dumps(case))
    assert run_case.main([str(hand / "case.json"), "--out", str(tmp_path / "r"), "--strict"]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "supplier_mismatch" in out and "task WRONG" in out


def test_the_committed_worked_example_passes(tmp_path, capsys):
    path = run_case.ROOT / "evaluation" / "examples" / "unseen_example" / "case.json"
    assert run_case.main([str(path), "--out", str(tmp_path), "--strict"]) == 0
    assert "PASS" in capsys.readouterr().out
