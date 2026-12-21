"""M9 analysis helpers on synthetic sessions (the committed files are checked by the script itself)."""
from scripts.m9_sim_analysis import _close, timeout_analysis


def _row(n, fault=None, latency=1.0, errors=(), outcome="pass"):
    return {"session": n, "fault": fault, "latency_s": latency, "errors": list(errors), "scenario": "extraction",
            "status": "failed" if fault else "answered", "outcome": outcome}


def test_timeout_analysis_reads_the_recorded_timeout():
    run = {"sessions": [_row(1), _row(2, "tool_timeout", 1804.2, ["extract_fields: timeout (no answer in 600.0s)"],
                                      "infra_failure"), _row(3, "tool_timeout", 3.3, [], "wrong_answer")]}
    t = timeout_analysis(run)
    assert t["recorded_timeout_s_by_tool"] == {"extract_fields": [600.0]}
    assert t["sessions_with_tool_timeout"] == 2 and t["sessions"][1]["timed_out_calls"] == 0
    assert t["share_of_session_seconds"] == round(1807.5 / 1808.5, 4)
    assert t["outcomes_of_tool_timeout_sessions"] == {"infra_failure": 1, "wrong_answer": 1}


def test_close_compares_nested_numbers():
    assert _close({"a": 0.1234, "b": {"c": 1}}, {"a": 0.1236, "b": {"c": 1}})
    assert not _close({"a": 1}, {"a": 1, "b": 2})
