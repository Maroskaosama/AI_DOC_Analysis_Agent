"""M9 alert-run analysis: Grafana check parser on a synthetic UTF-16 file, and the error counter."""
import json

from scripts.m9_alerts_analysis import grafana_check, run_report


def test_grafana_check_parses_panels_and_alerts(tmp_path):
    text = ("\ufeff\nAI Doc / Tools\n  data     Tool runs [A]\n  NO DATA  Tool errors [B]\n\n"
            "panels without data: 1 (expected)\n\nAlerts\n"
            "  firing    Prompt injection attempts (aidoc-injection-attempts, health ok)\n"
            "  inactive  Escalation spike (aidoc-escalation-spike, health ok)\n")
    f = tmp_path / "g.txt"
    f.write_bytes(text.encode("utf-16"))
    g = grafana_check(f)
    assert g["queries"] == 2 and g["with_data"] == 1
    assert g["by_dashboard"] == {"AI Doc / Tools": {"with_data": 1, "queries": 2}}
    assert g["no_data"] == ["AI Doc / Tools: Tool errors [B]"]
    assert [(a["alert"], a["state"]) for a in g["alerts"]] == [("Prompt injection attempts", "firing"),
                                                               ("Escalation spike", "inactive")]


def test_run_report_counts_errors_without_changing_the_file(tmp_path, monkeypatch):
    import scripts.m9_alerts_analysis as m

    monkeypatch.setattr(m, "plan_check", lambda run: {"matches_plan": True})
    sess = [{"session": 1, "trace_id": "a", "fault": "llm_slow", "status": "failed", "outcome": "infra_failure",
             "escalated": True, "latency_s": 30.0, "errors": ["extract_fields: timeout (no answer in 2.0s)"]},
            {"session": 2, "trace_id": "b", "fault": None, "status": "answered", "outcome": "pass",
             "escalated": False, "latency_s": 1.0, "errors": []}]
    monkeypatch.setattr("simulator.run.summarize", lambda s: {"sessions": len(s)})
    run = {"run_id": "r", "kind": "simulated", "model": "fake", "seed": 42, "phase": 1, "scenario": "latency",
           "fault_rate": 1.0, "created_at": "t", "wall_time_s": 1, "command": "c", "git": {"dirty": True},
           "summary": {"sessions": 2}, "sessions": sess}
    f = tmp_path / "r.json"
    f.write_text(json.dumps(run))
    before = f.read_bytes()
    r = run_report(f)
    assert f.read_bytes() == before
    assert r["errors_by_kind"] == {"extract_fields: timeout": 1}
    assert r["recorded_timeout_s_by_tool"] == {"extract_fields": [2.0]}
    assert r["summary_recomputed_equals_file"] and r["git_as_recorded"] == {"dirty": True}
    assert r["outcome_by_status"] == {"infra_failure/failed": 1, "pass/answered": 1}
