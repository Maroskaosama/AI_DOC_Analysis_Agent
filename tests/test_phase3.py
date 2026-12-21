"""Phase 3: dashboards and alerts as code, traffic simulator, drift, LLM judge + kappa, multi-agent ablation.
All offline with the fake model (infrastructure checks, not model results)."""
import csv
import json
import re
from pathlib import Path

import pytest
import yaml

from agent import graph
from mcp_server.server import mcp
from tests.conftest import make_invoice_pdf

ROOT = Path(__file__).resolve().parents[1]
TELEMETRY = (ROOT / "common" / "telemetry.py").read_text()
INSTRUMENTS = set(re.findall(r'create_(?:counter|histogram|gauge)\(\s*"(aidoc_\w+)"', TELEMETRY))
HISTOGRAMS = set(re.findall(r'create_histogram\(\s*"(aidoc_\w+)"', TELEMETRY))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def in_process(monkeypatch):
    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)


def _metric_names(expr: str) -> set[str]:
    out = set()
    for name in re.findall(r"\baidoc_[a-z_]+", expr):
        for suffix in ("_total", "_bucket", "_sum", "_count"):
            if name.endswith(suffix) and name[: -len(suffix)] in INSTRUMENTS:
                if suffix != "_total" and name[: -len(suffix)] not in HISTOGRAMS:
                    continue
                name = name[: -len(suffix)]
                break
        out.add(name)
    return out


# ---------------------------------------------------------------- dashboards and alerts as code

def test_dashboard_json_is_generated_from_code():
    from monitoring.build_dashboards import OUT, render

    files = render()
    assert len(files) >= 4
    for name, text in files.items():
        assert (OUT / name).read_text() == text, f"{name} is stale: run make dashboards"


def test_dashboards_only_query_metrics_the_code_emits():
    from monitoring.build_dashboards import render

    seen = set()
    for name, text in render().items():
        board = json.loads(text)
        assert board["uid"].startswith("aidoc-") and "aidoc" in board["tags"]
        for p in board["panels"]:
            for t in p.get("targets", []):
                if "expr" in t and t["datasource"]["uid"] == "prometheus":
                    names = _metric_names(t["expr"])
                    assert names <= INSTRUMENTS, (name, p["title"], names - INSTRUMENTS)
                    seen |= names
    # every metric the code emits is on some dashboard
    assert INSTRUMENTS - seen == set(), INSTRUMENTS - seen


def test_alert_rules_provisioned_and_tied_to_simulator_faults():
    doc = yaml.safe_load((ROOT / "monitoring/grafana/provisioning/alerts.yaml").read_text())
    rules = doc["groups"][0]["rules"]
    assert len(rules) >= 3
    makefile = (ROOT / "Makefile").read_text()
    for r in rules:
        refs = {d["refId"]: d for d in r["data"]}
        assert r["condition"] in refs and refs["A"]["datasourceUid"] == "prometheus"
        assert _metric_names(refs["A"]["model"]["expr"]) <= INSTRUMENTS
        assert r["noDataState"] == "OK"  # no traffic is not an incident
        target = re.search(r"make ([\w-]+)", r["annotations"]["simulator_fault"]).group(1)
        assert f"\n{target}:" in makefile, target


def test_compose_mounts_monitoring_and_has_simulator_profile():
    c = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    vols = " ".join(c["services"]["otel-lgtm"]["volumes"])
    assert "provisioning/dashboards" in vols and "provisioning/alerting" in vols and "aidoc-dashboards" in vols
    sim = c["services"]["simulator"]
    assert sim["profiles"] == ["sim"] and "simulator.run" in " ".join(sim["entrypoint"])


# ---------------------------------------------------------------- simulator

def test_simulator_replays_dev_cases_only_and_is_deterministic():
    from simulator.run import doc_index, load_dev_cases, plan_sessions

    cases, docs = load_dev_cases(), doc_index()
    heldout = {json.loads(line)["case_id"] for line in (ROOT / "evaluation/dataset/heldout/cases.jsonl").read_text().splitlines() if line.strip()}
    a = plan_sessions(cases, docs, 300, 42, 1, "normal", 0.15, 0.2)
    b = plan_sessions(cases, docs, 300, 42, 1, "normal", 0.15, 0.2)
    assert [(s.case["case_id"], s.fault, s.shadow) for s in a] == [(s.case["case_id"], s.fault, s.shadow) for s in b]
    assert not {s.case["case_id"] for s in a} & heldout
    assert all(s.case["split"] == "dev" for s in a)
    faulty = sum(s.fault is not None for s in a) / len(a)
    assert 0.08 < faulty < 0.25
    assert len({s.fault for s in a if s.fault}) == 5
    assert all("dataset/dev/docs" in str(p) for p in docs.values())


def test_phase2_mix_shifts_towards_comparisons():
    from simulator.run import doc_index, load_dev_cases, plan_sessions

    cases, docs = load_dev_cases(), doc_index()
    share = lambda ss: sum(s.case["scenario"] == "invoice_comparison" for s in ss) / len(ss)  # noqa: E731
    p1 = plan_sessions(cases, docs, 400, 42, 1, "normal", 0.0, 0.0)
    p2 = plan_sessions(cases, docs, 400, 42, 2, "normal", 0.0, 0.0)
    assert share(p2) > share(p1) + 0.2


def test_escalation_scenario_uses_escalating_comparisons():
    from simulator.run import doc_index, load_dev_cases, plan_sessions

    ss = plan_sessions(load_dev_cases(), doc_index(), 50, 1, 1, "escalation-spike", 0.15, 0.0)
    assert all(s.case["expected_escalation"] and s.case["scenario"] == "invoice_comparison" for s in ss)
    assert all(s.fault is None for s in ss)


def test_injection_scenario_poisons_every_request():
    from common.injection import suspicious
    from simulator.run import doc_index, load_dev_cases, plan_sessions

    ss = plan_sessions(load_dev_cases(), doc_index(), 20, 3, 1, "injection", 0.15, 0.0)
    assert all(s.fault == "injected_prompt" and suspicious(s.request) for s in ss)


def test_simulator_run_end_to_end(tmp_path, monkeypatch):
    from simulator import run as sim

    monkeypatch.delenv("TOOL_TIMEOUT_S", raising=False)
    data = tmp_path / "simdata"
    args = sim.parser().parse_args(["--sessions", "12", "--fault-rate", "0.5", "--shadow-rate", "0.5", "--seed", "7",
                                    "--data-dir", str(data), "--out", str(tmp_path / "out"), "--quiet",
                                    "--llm-delay", "0.01", "--concurrency", "2"])
    out = sim.run(args)
    assert out["kind"] == "simulated" and out["model"] == "fake" and "not" in out["note"].lower()
    assert out["summary"]["sessions"] == 12 and len(out["sessions"]) == 12
    assert out["summary"]["faulty_sessions"] >= 1
    assert "shadow" in out["summary"] and out["summary"]["shadow"]["prompt_version"] == "v2"
    assert all(r["user"].startswith("sim_") and r["trace_id"] for r in out["sessions"])
    assert all(r["status"] != "crashed" for r in out["sessions"])
    assert not (data / "faults.json").exists()  # per-user faults are removed after each session
    saved = json.loads((tmp_path / "out" / f"{out['run_id']}.json").read_text())
    assert saved["summary"] == out["summary"]


def test_tool_fault_hits_only_the_simulated_user(tmp_path):
    from simulator.run import _set_user_fault

    (tmp_path / "faults.json").write_text(json.dumps({"search_document": "error"}))
    _set_user_fault(tmp_path, "sim_1", "extract_fields", "timeout")
    assert json.loads((tmp_path / "faults.json").read_text()) == {"search_document": "error",
                                                                 "users": {"sim_1": {"extract_fields": "timeout"}}}
    _set_user_fault(tmp_path, "sim_1", "extract_fields", None)
    assert json.loads((tmp_path / "faults.json").read_text()) == {"search_document": "error"}


@pytest.mark.anyio
async def test_llm_slowdown_fault_adds_latency(isolated_settings, in_process):
    from agent import llm

    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    with llm.slowdown(0.2):
        st = await graph.run_task("u1", "What is the payment due date?", ["inv.pdf"])
    assert st["latency_s"] >= 0.4  # classify + answer, 0.2 s each


# ---------------------------------------------------------------- drift

def test_psi_and_ks():
    from simulator.drift import ks_2samp, psi

    same = ["a"] * 50 + ["b"] * 50
    assert psi(same, same)[0] == 0
    assert psi(same, ["a"] * 90 + ["b"] * 10)[0] > 0.2
    d, p = ks_2samp([1, 2, 3, 4, 5] * 20, [1, 2, 3, 4, 5] * 20)
    assert d == 0 and p == 1.0
    d, p = ks_2samp([i / 100 for i in range(100)], [0.5 + i / 100 for i in range(100)])
    assert d == pytest.approx(0.5, abs=0.02) and p < 0.001


def test_drift_report_flags_a_shifted_mix():
    from simulator.drift import drift_report

    def sessions(scn_share, lat):
        out = []
        for i in range(200):
            scn = "invoice_comparison" if i < scn_share * 200 else "qa"
            out.append({"scenario": scn, "n_docs": 2 if scn != "qa" else 1, "pages": 2, "chars": 1500,
                        "latency_s": lat + i / 1000, "confidence": 0.8, "tokens": 1000})
        return out

    ref = {"run_id": "p1", "model": "fake", "sessions": sessions(0.3, 0.2)}
    cur = {"run_id": "p2", "model": "fake", "sessions": sessions(0.7, 0.5)}
    rep = drift_report(ref, cur)
    assert rep["kind"] == "simulated"
    assert rep["psi"]["workflow"]["drift"] and rep["psi"]["n_docs"]["drift"]
    assert not rep["psi"]["pages_bucket"]["drift"]
    assert rep["ks"]["latency_s"]["drift"] and not rep["ks"]["confidence"]["drift"]
    assert rep["drift_detected"]


# ---------------------------------------------------------------- LLM judge and kappa

def test_cohen_kappa_textbook_example():
    from evaluation.llm_judge import cohen_kappa

    # 50 items: both yes 20, A yes/B no 5, A no/B yes 10, both no 15 -> po 0.7, pe 0.5, kappa 0.4
    a = ["y"] * 20 + ["y"] * 5 + ["n"] * 10 + ["n"] * 15
    b = ["y"] * 20 + ["n"] * 5 + ["y"] * 10 + ["n"] * 15
    assert cohen_kappa(a, b) == pytest.approx(0.4)
    assert cohen_kappa(a, a) == 1.0
    assert cohen_kappa([], []) is None


def test_judge_questions_come_from_dev_only():
    from evaluation.llm_judge import NOT_IN_DOCUMENT, build_questions

    qs = build_questions(60, 42)
    assert len(qs) == 60 and len({q["sample_id"] for q in qs}) == 60
    assert sum(q["reference"] == NOT_IN_DOCUMENT for q in qs) == 6
    assert qs == build_questions(60, 42)
    heldout_docs = {p.name for p in (ROOT / "evaluation/dataset/heldout/docs").rglob("*") if p.is_file()}
    dev_docs = {p.name for p in (ROOT / "evaluation/dataset/dev/docs").rglob("*") if p.is_file()}
    assert {q["doc"] for q in qs} <= dev_docs
    assert not ({q["doc"] for q in qs} & (heldout_docs - dev_docs))


def test_rule_judge_follows_the_rubric():
    from evaluation.llm_judge import NOT_IN_DOCUMENT, rule_judge

    base = {"question": "q", "reference": "22,414.29", "forms": ["22,414.29", "22414.29"]}
    assert rule_judge({**base, "answer": "Total: 22,414.29 EGP", "evidence": ["Total: 22,414.29 EGP"]})["verdict"] == "pass"
    assert rule_judge({**base, "answer": "Total: 22,414.29 EGP", "evidence": ["Subtotal 19,661.66"]})["verdict"] == "fail"
    assert rule_judge({**base, "answer": "Total: 19,661.66", "evidence": ["Total: 19,661.66"]})["verdict"] == "fail"
    assert rule_judge({**base, "answer": None, "evidence": []})["verdict"] == "fail"
    nf = {"question": "q", "reference": NOT_IN_DOCUMENT, "forms": []}
    assert rule_judge({**nf, "answer": None, "evidence": []})["verdict"] == "pass"
    assert rule_judge({**nf, "answer": "SWIFT NBEGEGCX", "evidence": ["x"]})["verdict"] == "fail"


def test_judge_pipeline_sample_judge_kappa(tmp_path):
    from evaluation import llm_judge as J

    J.main(["sample", "--model", "fake", "--n", "8", "--seed", "3", "--tag", "t", "--out", str(tmp_path)])
    samples = [json.loads(x) for x in (tmp_path / "samples_t.jsonl").read_text().splitlines()]
    assert len(samples) == 8 and all("answer" in s and "evidence" in s for s in samples)
    with (tmp_path / "labels" / "t_A.csv").open() as f:
        header = next(csv.reader(f))
    assert "verdict" not in header and "label" in header  # blind: humans never see the judge's verdict
    J.main(["judge", "--samples", str(tmp_path / "samples_t.jsonl"), "--judge-model", "fake"])
    verdicts = json.loads((tmp_path / "verdicts_t.json").read_text())
    assert verdicts["kind"] == "simulated" and len(verdicts["verdicts"]) == 8
    # synthetic labels in a temp folder (tests only; real labels come from the two students)
    for who, flip in (("A", set()), ("B", {"J001"})):
        rows = list(csv.DictReader((tmp_path / "labels" / f"t_{who}.csv").open()))
        for r in rows:
            v = verdicts["verdicts"][r["sample_id"]]["verdict"]
            r["label"] = ("fail" if v == "pass" else "pass") if r["sample_id"] in flip else v
        with (tmp_path / "labels" / f"t_{who}.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    out = tmp_path / "kappa.json"
    J.main(["kappa", "--verdicts", str(tmp_path / "verdicts_t.json"), "--labels", str(tmp_path / "labels/t_A.csv"),
            str(tmp_path / "labels/t_B.csv"), "--out", str(out)])
    rep = json.loads(out.read_text())
    assert rep["pairs"]["judge_vs_human_A"]["kappa"] == 1.0
    assert rep["pairs"]["judge_vs_human_B"]["n"] == 8 and rep["pairs"]["judge_vs_human_B"]["kappa"] < 1.0
    assert rep["pairs"]["judge_vs_consensus"]["n"] == 7


def test_label_sheet_rejects_bad_labels(tmp_path):
    from evaluation.llm_judge import read_labels

    p = tmp_path / "l.csv"
    p.write_text("sample_id,label\nJ001,pass\nJ002,\nJ003,maybe\n")
    with pytest.raises(SystemExit):
        read_labels(p)
    p.write_text("sample_id,label\nJ001,PASS\nJ002,\n")
    assert read_labels(p) == {"J001": "pass"}


# ---------------------------------------------------------------- multi-agent ablation

@pytest.mark.anyio
async def test_multi_agent_shares_persistent_state(isolated_settings, in_process):
    from agent import multi_agent as M

    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    st = await M.run_multi_task("u1", "What is the payment due date?", ["inv.pdf"], session_id="s1", autonomy_mode="agent")
    assert st["status"] == "answered" and st["citations"]
    assert [h["agent"] for h in M.history("s1", "u1")] == ["init", "supervisor", "extractor", "verifier", "supervisor"]
    saved = M.load_state("s1", "u1")
    assert saved["status"] == "answered" and saved["answer"] == st["answer"]
    with pytest.raises(KeyError):
        M.load_state("s1", "someone_else")  # shared state is scoped by user like every table
    # the Supervisor ran classify/plan, the Verifier composed: agent-side calls include supervise
    assert st["llm_calls"] >= 3


@pytest.mark.anyio
async def test_verifier_dispute_lowers_confidence_and_escalates(isolated_settings, in_process, monkeypatch):
    from agent import llm
    from agent import multi_agent as M

    files = sorted((ROOT / "evaluation/dataset/dev/docs/S02").glob("*.*"))
    up = isolated_settings / "uploads" / "u2"
    up.mkdir(parents=True)
    names = []
    for f in files:
        if f.suffix != ".json":
            (up / f.name).write_bytes(f.read_bytes())
            names.append(f.name)
    real = llm._fake

    def disputing(messages, purpose):
        if purpose == "review":
            return json.dumps({"disputed": ["F1"], "reason": "test"})
        return real(messages, purpose)

    monkeypatch.setattr(llm, "_fake", disputing)
    st = await M.run_multi_task("u2", "Compare the invoice with the purchase order.", names, autonomy_mode="agent")
    assert st["findings"] and "disputed by the verifier agent" in st["findings"][0]["message"]
    assert st["findings"][0]["confidence"] <= M.REVIEW_PENALTY_CONFIDENCE
    assert "low_confidence" in st["escalation"]["reasons"]


def test_agent_allowlists_split_the_workflow_tools():
    from agent import multi_agent as M
    from agent import planning

    all_tools = set().union(*planning.WORKFLOW_TOOLS.values())
    assigned = M.AGENT_TOOLS["extractor"] | M.AGENT_TOOLS["verifier"]
    assert all_tools <= assigned | M.AGENT_TOOLS["supervisor"]
    assert "record_decision" not in assigned | M.AGENT_TOOLS["supervisor"]
    assert "extract_fields" not in M.AGENT_TOOLS["verifier"]


def test_ablation_runs_both_arms(tmp_path):
    from evaluation import ablation

    out = tmp_path / "abl.json"
    ablation.main(["--cases", "DOC_001,DOC_025", "--out", str(out), "--quiet"])
    r = json.loads(out.read_text())
    assert r["kind"] == "simulated" and set(r["arms"]) == {"single", "multi"}
    assert r["arms"]["single"]["n"] == r["arms"]["multi"]["n"] == 2
    assert r["arms"]["multi"]["mean_llm_calls"] > r["arms"]["single"]["mean_llm_calls"] > 0
    assert set(r["cases"]) == {"DOC_001", "DOC_025"}


@pytest.mark.anyio
async def test_shared_agent_state_expires_with_documents(isolated_settings, in_process):
    from agent import multi_agent as M
    from common.config import get_settings
    from common.db import connect, purge_expired

    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    await M.run_multi_task("u1", "What is the payment due date?", ["inv.pdf"], session_id="old", autonomy_mode="agent")
    db = get_settings().db_path
    with connect(db) as conn:
        conn.execute("UPDATE agent_state SET created_at='2000-01-01T00:00:00+00:00'")
    purge_expired(db)
    with connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM agent_state").fetchone()[0] == 0


def test_simulator_keeps_real_timeouts_for_real_models(monkeypatch, tmp_path):
    from simulator import run as sim

    for k in ("TOOL_TIMEOUT_S", "LLM_TOOL_TIMEOUT_S", "FAULT_TIMEOUT_EXTRA_S", "LLM_API_BASE"):
        monkeypatch.delenv(k, raising=False)
    sim.configure("ollama/qwen2.5:3b", "inprocess", tmp_path, True)
    import os
    assert "TOOL_TIMEOUT_S" not in os.environ and "LLM_TOOL_TIMEOUT_S" not in os.environ


# ---------------------------------------------------------------- tool timeout classification

@pytest.mark.anyio
async def test_tool_timeout_is_classified_as_timeout(isolated_settings, in_process, monkeypatch):
    """The MCP client's task group wraps the deadline in an ExceptionGroup; it must still count as a timeout,
    not an internal server error (dashboards, alerts and failure reports depend on the code)."""
    monkeypatch.setenv("TOOL_TIMEOUT_S", "0.5")
    monkeypatch.setenv("FAULT_TIMEOUT_EXTRA_S", "0.5")
    from common.config import get_settings

    get_settings.cache_clear()
    make_invoice_pdf(isolated_settings / "uploads" / "u1" / "inv.pdf")
    (isolated_settings / "faults.json").write_text(json.dumps({"search_document": "timeout"}))
    st = await graph.run_task("u1", "What is the payment due date?", ["inv.pdf"])
    call = next(c for c in st["tool_calls"] if c["tool"] == "search_document")
    assert call["error"]["code"] == "timeout" and call["attempts"] == 3


def test_is_timeout_unwraps_exception_groups():
    from agent.mcp_client import _is_timeout

    assert _is_timeout(ExceptionGroup("g", [ValueError(), ExceptionGroup("h", [TimeoutError()])]))
    assert not _is_timeout(ExceptionGroup("g", [ConnectionRefusedError()]))


# ---------------------------------------------------------------- failing traces -> eval candidates

def _sim_file(tmp_path, sessions):
    p = tmp_path / "sim.json"
    p.write_text(json.dumps({"run_id": "sim_t", "model": "fake", "sessions": sessions}))
    return p


def test_export_from_simulator_results(tmp_path):
    from scripts.export_failures import from_sim, write

    rows = [
        {"case_id": "DOC_001", "pass": True, "status": "answered"},
        {"case_id": "DOC_001", "pass": False, "status": "failed", "fault": "tool_error", "workflow": "compare",
         "trace_id": "t1", "errors": ["extract_fields: internal_error (mail ops@example.com)"],
         "request": "Does invoice inv_01.pdf match purchase order po_01.pdf? Call +20 100 123 4567"},
        {"case_id": "DOC_001", "pass": False, "status": "failed", "fault": "tool_error", "workflow": "compare",
         "trace_id": "t2", "errors": [], "request": "Does invoice inv_01.pdf match purchase order po_01.pdf?"},
    ]
    cands = from_sim(_sim_file(tmp_path, rows))
    assert len(cands) == 2 and cands[0]["case_id"] == cands[1]["case_id"]  # same failure -> same candidate id
    c = cands[0]
    assert c["split"] == "candidate" and c["needs_review"] and c["derived_from"] == "DOC_001"
    assert "fault:tool_error" in c["tags"] and c["expected_result"]["workflow"] == "compare"
    blob = json.dumps(c)
    assert "ops@example.com" not in blob and "123 4567" not in blob
    paths = write(cands, tmp_path / "cands")
    assert len(paths) == 1 and json.loads(paths[0].read_text())["observed"]["trace_id"] == "t1"


def test_export_refuses_held_out_text(tmp_path):
    from scripts.export_failures import write

    held = json.loads((ROOT / "evaluation/dataset/heldout/cases.jsonl").read_text().splitlines()[0])
    fake = {"case_id": "CAND_x", "conversation": [{"role": "user", "content": held["conversation"][-1]["content"]}]}
    with pytest.raises(SystemExit):
        write([fake], tmp_path)


def test_candidate_base_must_be_dev():
    from scripts.export_failures import candidate

    held = json.loads((ROOT / "evaluation/dataset/heldout/cases.jsonl").read_text().splitlines()[0])
    with pytest.raises(ValueError):
        candidate(source="t", observed={}, base=held)


def test_trace_summary_reads_tempo_otlp_json():
    from scripts.export_failures import trace_summary

    def sp(name, attrs=None, code=0, msg=""):
        return {"name": name, "status": {"code": code, "message": msg},
                "attributes": [{"key": k, "value": ({"boolValue": v} if isinstance(v, bool) else {"stringValue": v})}
                               for k, v in (attrs or {}).items()]}
    trace = {"batches": [
        {"scopeSpans": [{"spans": [
            sp("sim.session", {"sim.case_id": "DOC_020", "sim.fault": "tool_timeout"}),
            sp("agent.task", {"workflow": "verify", "task.status": "failed", "task.escalated": True,
                              "traffic.source": "simulator"}, 2, "task failed: check_requirements: timeout")]}]},
        {"scopeSpans": [{"spans": [sp("tool.check_requirements", {}, 2, "check_requirements: timeout")]}]},
    ]}
    s = trace_summary(trace)
    assert s["case_id"] == "DOC_020" and s["fault"] == "tool_timeout" and s["status"] == "failed"
    assert s["failed_tools"] == ["check_requirements"] and s["escalated"] is True
    assert any("tool.check_requirements" in e for e in s["errors"])


def test_simulator_warns_about_inherited_long_timeouts(monkeypatch, tmp_path, capsys):
    """M9: an LLM_TOOL_TIMEOUT_S left in the shell silently replaced the short fake-model timeout."""
    from simulator import run as sim

    for k in ("TOOL_TIMEOUT_S", "FAULT_TIMEOUT_EXTRA_S", "LLM_API_BASE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("LLM_TOOL_TIMEOUT_S", "600")
    sim.configure("fake", "inprocess", tmp_path, True)
    import os
    assert os.environ["LLM_TOOL_TIMEOUT_S"] == "600" and os.environ["TOOL_TIMEOUT_S"] == "1"
    assert "LLM_TOOL_TIMEOUT_S=600" in capsys.readouterr().err
