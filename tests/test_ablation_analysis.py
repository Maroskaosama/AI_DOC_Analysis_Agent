"""C8 analysis script: decision rule and attribution of lost cases (no model needed)."""
from scripts.ablation_analysis import decision, paired, per_case


def _arm(ts, esc, p50):
    return {"task_success": ts, "escalation_accuracy": esc, "latency_p50_s": p50}


def test_rule_keeps_single_agent_without_a_5_point_gain():
    d = decision({"single": _arm(0.9, 0.9, 6.0), "multi": _arm(0.94, 0.93, 6.5)})
    assert d["decision"] == "single agent" and not d["adopt_multi_agent"]


def test_rule_adopts_multi_agent_on_a_gain_within_the_latency_limit():
    assert decision({"single": _arm(0.8, 0.8, 6.0), "multi": _arm(0.86, 0.8, 11.9)})["adopt_multi_agent"]
    assert not decision({"single": _arm(0.8, 0.8, 6.0), "multi": _arm(0.9, 0.8, 12.1)})["adopt_multi_agent"]


def _row(ok, status, calls):
    return {"pass": ok, "status": status, "tool_calls": 2, "llm_calls": calls, "latency_s": 1.0}


def test_one_extra_call_points_to_the_supervisor_two_are_ambiguous():
    cases = {
        "Q1": {"single#1": _row(True, "answered", 2), "multi#1": _row(False, "escalated", 3)},
        "C1": {"single#1": _row(True, "answered", 2), "multi#1": _row(False, "escalated", 4)},
        "S1": {"single#1": _row(True, "answered", 2), "multi#1": _row(True, "answered", 3)},
    }
    labels = {k: {"scenario": "qa", "expected_escalation": False} for k in cases}
    rows = {r["case_id"]: r for r in per_case(cases, labels)}
    assert set(rows) == {"Q1", "C1"}
    assert rows["Q1"]["cause_of_loss"].startswith("supervisor")
    assert rows["C1"]["cause_of_loss"].startswith("verifier review or supervisor")
    p = paired(cases)
    assert p["runs"]["single_only"] == 2 and p["runs"]["both_pass"] == 1
