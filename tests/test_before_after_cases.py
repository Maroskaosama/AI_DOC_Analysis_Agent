"""scripts/before_after_cases.py: case-level before/after, retro-classification of pre-PR #19 rows, McNemar."""
import pytest

from scripts.before_after_cases import compare, outcome


def _old(cid, passed=False, status="answered", errors=()):
    return {"case_id": cid, "scenario": "qa", "pass": passed, "status": status, "workflow": "qa", "errors": list(errors)}


def _new(cid, out, kind=None):
    return {"case_id": cid, "scenario": "qa", "pass": out == "pass", "outcome": out, "workflow": "qa",
            "infra_error": {"kind": kind} if kind else None}


def test_old_rows_are_retro_classified_from_their_error_text():
    assert outcome(_old("a", passed=True)) == ("pass", "recorded")
    assert outcome(_old("a", status="crashed", errors=["Timeout: litellm.Timeout: Read timed out."]))[0] == "infra_failure"
    assert outcome(_old("a", status="crashed", errors=["APIConnectionError: [WinError 10054] forcibly closed"])) == \
        ("infra_failure", "retro: connection/server")
    assert outcome(_old("a", status="failed", errors=["extract_fields: timeout (model call failed: Timeout)"]))[0] == "infra_failure"
    assert outcome(_old("a", status="crashed", errors=["KeyError: 'x'"]))[0] == "agent_error"
    assert outcome(_old("a", status="not_found", errors=["answer not supported by its citations; dropped"])) == ("wrong_answer", "retro")
    assert outcome(_new("a", "infra_failure", "timeout")) == ("infra_failure", "recorded: timeout")


def test_transitions_and_exact_mcnemar():
    before = {"run_id": "b", "cases": [_old("p", passed=True), _old("t", status="crashed", errors=["Timeout"]),
                                       _old("w", status="not_found")]}
    after = {"run_id": "a", "cases": [_new("p", "pass"), _new("t", "pass"), _new("w", "wrong_answer")]}
    r = compare(before, after)
    assert r["transitions"] == {"infra_failure -> pass": 1, "pass -> pass": 1, "wrong_answer -> wrong_answer": 1}
    assert r["mcnemar"] == {"before_only_pass": 0, "after_only_pass": 1, "p_exact": 1.0}


def test_refuses_different_case_lists():
    with pytest.raises(SystemExit):
        compare({"cases": [_old("a")]}, {"cases": [_new("b", "pass")]})
