"""C3 audit exports: unchanged evidence, recomputable results, and no claim the exports cannot support."""
import json
import shutil

import pytest

from evaluation import user_study as U
from evaluation import user_study_audit as A
from scripts import verify_submission as vs


def test_committed_result_recomputes_from_the_unchanged_exports():
    rep = A.analyse()
    assert json.loads(A.OUT.read_text(encoding="utf-8")) == rep
    assert [p["tester"] for p in rep["participants"]] == ["T1", "T2", "T3", "T4", "T5", "T6"]
    t = rep["totals"]
    assert (t["escalations"], t["decisions"], t["rejections"], t["approvals"]) == (12, 11, 11, 0)
    assert t["escalations_with_both_expected_differences"] == 12
    assert t["escalations_without_a_recorded_decision"] == ["T3 #11"]
    assert rep["audit_stores"] == [["T1", "T2", "T3"], ["T4"], ["T5", "T6"]]


def test_an_edited_export_is_refused(tmp_path):
    folder = tmp_path / "exports"
    shutil.copytree(A.EXPORTS, folder)
    f = next(folder.glob("*.csv"))
    f.write_bytes(f.read_bytes().replace(b"decision.reject", b"decision.approve", 1))
    with pytest.raises(SystemExit, match="SHA256SUMS"):
        A.analyse(folder)


def test_incomplete_testers_never_satisfy_the_c3_check(tmp_path, monkeypatch):
    (tmp_path / "results").mkdir()
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    monkeypatch.setattr(vs, "RESULTS", tmp_path / "results")

    def status(complete):
        (tmp_path / "results" / "user_study_x.json").write_text(json.dumps(
            {"kind": "human", "n_testers": 6, "complete_testers": complete}))
        rep = vs.Report()
        vs.check_evidence(rep)
        return next(c.status for c in rep.checks if c.name == "5+ user tests (results)")

    assert status([]) == vs.PENDING
    assert status(["T1", "T2", "T3", "T4", "T5"]) == vs.PASS


def test_blank_cells_in_the_sheets_are_refused_not_filled():
    rows = [{"tester": "T1", "mode": "app", "task": "2"}]
    errors = U.validate(rows, [{"tester": "T1"}])
    assert any("success" in e for e in errors) and any("seconds: missing" in e for e in errors)
    assert any("q1..q10" in e for e in errors)


def test_recording_sheets_are_unchanged_and_contradictions_are_reported():
    assert len(A.check_hashes(A.SHEETS, "*.pdf")) == 6
    rows = U._read(U.STUDY_DIR / "sessions.csv")
    found = A.cross_check(A.analyse(), rows)
    assert [x[:2] for x in found if "task 2: sheet" in x and "interval" in x] == ["T1", "T3", "T4", "T5", "T6"]
    agreeing = [{"tester": "T2", "mode": "app", "task": "2", "success": "yes", "seconds": "60", "asked_help": "no"}]
    assert A.cross_check(A.analyse(), agreeing) == []
