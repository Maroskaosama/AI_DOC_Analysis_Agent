"""C3 audit exports: unchanged evidence, recomputable results, and no claim the exports cannot support."""
import json
import shutil

import pytest

from evaluation import user_study as U
from evaluation import user_study_audit as A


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


def test_committed_sheets_report_help_and_unreliable_times_openly():
    rep = U.report(U._read(U.STUDY_DIR / "sessions.csv"), U._read(U.STUDY_DIR / "sus.csv"), "conflicts with the log")
    c = rep["completion"]
    assert (c["completed"], c["independent"], c["with_help"], c["n"]) == (30, 12, 18, 30)
    assert c["score_under_script_criteria"] == 0.8
    assert rep["sus"]["status"] == "not collected" and rep["sus"]["mean"] is None
    assert rep["app_tasks"]["2"]["median_seconds"] is None and len(rep["app_tasks"]["2"]["recorded_seconds"]) == 6
    assert rep["meets_rubric_5_users"] and not rep["meets_c3_min_testers"]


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
