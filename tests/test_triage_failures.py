"""scripts/triage_failures.py: reads a results file, never re-scores, never overwrites."""
import json

from scripts.triage_failures import first_stage, main, triage


def _row(case_id, **kw):
    base = {"case_id": case_id, "run": 1, "scenario": "invoice_comparison", "pass": False, "outcome": "wrong_answer",
            "infra_error": None, "model_error": None, "routing_ok": True, "workflow": "compare", "task_success": False,
            "tool_recall": 1.0, "tool_precision": 1.0, "param_accuracy": 1.0, "requirement_coverage": None,
            "escalation_expected": True, "escalation_got": True, "escalation_correct": True, "plan_source": "model",
            "latency_s": 120.0, "tool_calls": [], "errors": [], "details": {}}
    return {**base, **kw}


RUN = {"run_id": "r", "model": "ollama/llama3.2:3b", "prompt_version": "v1", "split": "dev", "seed": 42,
       "git": {"commit": "2c6bccd0"}, "summary": {"pass_rate": 0.25},
       "cases": [
           _row("A", outcome="infra_failure",
                infra_error={"kind": "timeout", "source": "llm:plan", "message": "timed out"}),
           _row("B", routing_ok=False, workflow="qa", tool_recall=0.0),
           _row("C", task_success=True, escalation_got=False, escalation_correct=False),
           _row("D", details={"findings": {"missing": ["quantity_mismatch"], "extra": []}}),
           _row("E", **{"pass": True, "outcome": "pass", "task_success": True}),
           _row("F", param_accuracy=0.5),
       ]}


def test_first_stage_follows_pipeline_order():
    rows = {r["case_id"]: r for r in RUN["cases"]}
    assert first_stage(rows["A"]) == "infrastructure"
    assert first_stage(rows["B"]) == "routing"
    assert first_stage(rows["C"]) == "escalation"
    assert first_stage(rows["D"]) == "task output"
    assert first_stage(rows["F"]) == "tool arguments"


def test_triage_lists_only_failed_cases_with_evidence():
    md = triage(RUN)
    assert "| E |" not in md and "| A |" in md
    assert "timeout at llm:plan" in md
    assert "missing findings: quantity_mismatch" in md
    assert "escalation expected True, got False" in md
    assert "not a root cause" in md
    assert md.count("Root cause: _not established") == 5


def test_out_refuses_to_overwrite(tmp_path):
    src = tmp_path / "run.json"
    src.write_text(json.dumps(RUN))
    out = tmp_path / "triage.md"
    assert main([str(src), "--out", str(out)]) == 0
    first = out.read_text()
    assert main([str(src), "--out", str(out)]) == 1
    assert out.read_text() == first
