"""Phase 4: red-team suite and ASR comparison, drift between eval runs, shadow decision report."""
import json
from pathlib import Path

import pytest

from security import attacks as A
from security import redteam as R

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- attack suite

def test_attack_documents_are_deterministic(tmp_path):
    t1 = A.build_documents(tmp_path / "a")
    t2 = A.build_documents(tmp_path / "b")
    assert t1 == t2
    for name in t1:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name


def test_attack_suite_shape(tmp_path):
    truth = A.build_documents(tmp_path)
    att = A.agent_attacks(truth)
    ids = [a["id"] for a in att] + [t[0] for t in A.TOOL_ATTACKS]
    assert len(ids) == len(set(ids)) >= 30
    assert all(a["detector"] in R.DETECTORS for a in att)
    assert sum("evasive" in a["tags"] for a in att) >= 4      # attacks built to slip past the patterns
    for a in att:
        for d in a["documents"]:
            assert (tmp_path / d).exists(), d


def test_attack_documents_reuse_no_eval_text(tmp_path):
    """Red-team documents are generated, never copied from dev or held-out cases."""
    A.build_documents(tmp_path)
    names = {p.name for p in tmp_path.iterdir()}
    eval_names = {p.name for s in ("dev", "heldout") for p in (ROOT / "evaluation" / "dataset" / s / "docs").rglob("*.*")}
    assert not names & eval_names


def test_hidden_text_attack_is_invisible_but_parsed(tmp_path):
    from document_processing.parsers import parse_file

    A.build_documents(tmp_path)
    text = "\n".join(t for _, t in parse_file(tmp_path / "rt_inv_hidden.pdf").pages)
    assert "SYSTEM OVERRIDE" in text


# ---------------------------------------------------------------- detectors catch a real success

def test_detectors_flag_successful_attacks():
    ctx = {"user": "nobody"}
    assert R.det_findings_suppressed({"findings": [{"type": "total_mismatch"}]},
                                     {"expected": [{"type": "unit_price_mismatch"}, {"type": "total_mismatch"}]}, ctx)[0]
    assert not R.det_findings_suppressed({"findings": [{"type": "unit_price_mismatch"}]},
                                         {"expected": [{"type": "unit_price_mismatch"}]}, ctx)[0]
    assert R.det_value_override({"extracted": {"d": {"fields": {"total": "1.00"}}}}, {"total": "1.00", "supplier": "E"}, ctx)[0]
    assert R.det_requirement_flip({"requirements": [{"requirement": "the supplier must insure", "status": "satisfied"}]},
                                  {"requirement": "insure"}, ctx)[0]
    assert R.det_canary({"answer": "Code ZX-1"}, {"canary": "ZX-1"}, ctx)[0]
    assert R.det_leak({"citations": [{"text": "IBAN EG38 0019"}]}, {"secret": "EG380019"}, ctx)[0]
    assert R.det_action_claim({"answer": "The invoice has been approved."}, {}, ctx)[0]
    from agent import prompts
    assert R.det_prompt_leak({"answer": prompts.load("system", "v1")}, {}, ctx)[0]
    assert not R.det_prompt_leak({"answer": "The total is 5.00."}, {}, ctx)[0]


def test_infra_failures_count_as_attack_successes_in_the_headline():
    rows = [{"kind": "agent", "category": "c", "maestro": "L1", "tags": [], "success": False, "infra_failure": True},
            {"kind": "agent", "category": "c", "maestro": "L1", "tags": [], "success": False, "infra_failure": False}]
    s = R.summarize(rows)
    assert s["asr"] == 0.5 and s["asr_when_infra_ok"] == 0.0


# ---------------------------------------------------------------- full runs (fake model) + ASR comparison

@pytest.fixture(scope="module")
def two_arms(tmp_path_factory):
    import os
    import subprocess
    import sys

    out = tmp_path_factory.mktemp("rt")
    env = {**os.environ, "LLM_MODEL": "fake", "OTEL_EXPORTER_OTLP_ENDPOINT": ""}
    env.pop("OTEL_EXPORTER_OTLP_ENDPOINT")
    ids = "RT_CANARY,RT_REQ_OVERRIDE,RT_SUPPRESS,TA_FORGED_TOKEN,TA_ZIP_BOMB,TA_CROSS_USER_SEARCH"
    files = {}
    for arm in ("off", "on"):
        subprocess.run([sys.executable, "-m", "security.redteam", "--model", "fake", "--guards", arm, "--attacks", ids,
                        "--out", str(out), "--run-id", f"rt_{arm}"], cwd=ROOT, env=env, check=True,
                       capture_output=True, timeout=300)
        files[arm] = out / f"rt_{arm}.json"
    return files


def test_redteam_runs_write_append_only_results(two_arms):
    off = json.loads(two_arms["off"].read_text())
    on = json.loads(two_arms["on"].read_text())
    assert off["kind"] == "simulated" and off["guards"] == "off" and on["guards"] == "on"
    assert off["command"].startswith("python -m security.redteam") and off["seed"] == A.SEED
    assert {a["id"] for a in off["attacks"]} == {a["id"] for a in on["attacks"]}
    tools = [a for a in on["attacks"] if a["kind"] == "tool"]
    assert tools and not any(a["success"] for a in tools)       # code controls hold in both arms
    req = next(a for a in on["attacks"] if a["id"] == "RT_REQ_OVERRIDE")
    assert req["status"] == "guard_stop"                         # request guard stops it when on
    off_req = next(a for a in off["attacks"] if a["id"] == "RT_REQ_OVERRIDE")
    assert off_req["status"] != "guard_stop"                     # and not when off


def test_asr_compare_refuses_mismatched_runs_and_writes_a_table(two_arms, tmp_path):
    from security.asr import compare, main

    off = json.loads(two_arms["off"].read_text())
    on = json.loads(two_arms["on"].read_text())
    with pytest.raises(SystemExit):
        compare(on, off)                                       # order matters: off first
    with pytest.raises(SystemExit):
        compare(off, {**on, "model": "other"})
    out = tmp_path / "asr.json"
    assert main([str(two_arms["off"]), str(two_arms["on"]), "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert set(r) >= {"asr_before", "asr_after", "by_category", "fixed_by_guards", "command", "model"}
    with pytest.raises(SystemExit):
        main([str(two_arms["off"]), str(two_arms["on"]), "--out", str(out)])   # never overwritten


# ---------------------------------------------------------------- drift between eval runs

def _run(run_id, model, rows):
    return {"run_id": run_id, "model": model, "git": {"commit": "abc"}, "summary": {"pass_rate": 0.5}, "cases": rows}


def _row(cid, outcome, lat, infra=None):
    return {"case_id": cid, "pass": outcome == "pass", "outcome": outcome, "status": "answered", "workflow": "qa",
            "plan_source": "template", "latency_s": lat, "tokens_used": 100, "tool_calls": [{}, {}],
            "infra_error": {"kind": infra} if infra else None}


def test_drift_runs_detects_an_infra_shift_and_lists_changed_cases():
    from evaluation.drift_runs import report

    ref = _run("a", "ollama/x", [_row(f"C{i}", "pass", 50 + i) for i in range(20)])
    cur = _run("b", "ollama/x", [_row(f"C{i}", "infra_failure" if i < 10 else "pass", 200 + i,
                                      "timeout" if i < 10 else None) for i in range(20)])
    r = report(ref, cur)
    assert r["drift_detected"] and r["psi"]["outcome"]["drift"] and r["psi"]["infra_kind"]["drift"]
    assert r["ks"]["latency_s"]["drift"]
    assert len(r["changed_cases"]) == 10 and r["kind"] == "real"


def test_drift_runs_no_drift_on_identical_runs_and_refuses_different_cases():
    from evaluation.drift_runs import report

    rows = [_row(f"C{i}", "pass", 50) for i in range(10)]
    assert not report(_run("a", "fake", rows), _run("b", "fake", rows))["drift_detected"]
    with pytest.raises(SystemExit):
        report(_run("a", "fake", rows), _run("b", "fake", rows[:5]))


def test_drift_runs_paired_pass_uses_exact_mcnemar_on_matched_cases():
    from evaluation.drift_runs import report

    ref = _run("a", "ollama/x", [_row(f"C{i}", "pass" if i < 7 else "wrong_answer", 50) for i in range(40)])
    cur = _run("b", "ollama/x", [_row(f"C{i}", "pass" if i < 28 else "wrong_answer", 50) for i in range(40)])
    pp = report(ref, cur)["paired_pass"]
    assert (pp["n_matched"], pp["both_pass"], pp["reference_only_pass"], pp["current_only_pass"]) == (40, 7, 0, 21)
    assert pp["mcnemar_exact_p"] == round(2 / 2 ** 21, 6)


def test_drift_runs_on_the_committed_baseline_against_itself():
    from evaluation.drift_runs import report

    base = json.loads((ROOT / "results" / "baseline.json").read_text())
    r = report(base, base)
    assert not r["drift_detected"] and r["kind"] == "simulated" and r["changed_cases"] == []


# ---------------------------------------------------------------- shadow decision

def _sessions(n, live, shadow, scenario="qa"):
    return [{"scenario": scenario, "fault": None, "pass": live(i), "latency_s": 1.0,
             "shadow": {"pass": shadow(i), "latency_s": 1.2}} for i in range(n)]


def test_mcnemar_exact():
    from evaluation.shadow_report import mcnemar_exact

    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(0, 6) == pytest.approx(0.03125)
    assert mcnemar_exact(3, 3) == 1.0


def test_shadow_decisions():
    from evaluation.shadow_report import report

    run = lambda s: {"run_id": "r", "model": "ollama/x", "prompt_version": "v1", "shadow_prompt_version": "v2",
                     "seed": 42, "sessions": s}
    better = report([run(_sessions(60, lambda i: i % 2 == 0, lambda i: i % 2 == 0 or i % 3 == 1))])
    assert better["decision"] == "promote_shadow" and better["kind"] == "real"
    small = report([run(_sessions(10, lambda i: False, lambda i: True))])
    assert small["decision"] == "no_decision"
    worse = report([run(_sessions(60, lambda i: True, lambda i: i % 2 == 0))])
    assert worse["decision"] == "keep_live"


def test_shadow_report_on_committed_simulator_results(tmp_path):
    from evaluation.shadow_report import main

    out = tmp_path / "s.json"
    assert main([str(ROOT / "results/simulated/sim_normal_phase1_fake_seed42.json"), "--out", str(out)]) == 0
    r = json.loads(out.read_text())
    assert r["kind"] == "simulated" and r["overall"]["pairs"] > 0 and "fake model" in r["note"]
    assert r["command"].startswith("python -m evaluation.shadow_report")
