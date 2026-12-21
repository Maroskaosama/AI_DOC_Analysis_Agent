"""Phase 3 scripts follow the Phase 2 evidence rules: append-only results, checkpoint/resume, complete human labels,
and validated user-study sheets (nothing simulated or padded)."""
import csv
import json

import pytest

from evaluation.checkpoint import Checkpoint


# ---------------------------------------------------------------- checkpoint helper

def test_checkpoint_resume_and_config_guard(tmp_path):
    ck = Checkpoint("r1", {"model": "fake", "n": 3}, resume=False, folder=tmp_path)
    ck.add("a", {"x": 1})
    with pytest.raises(SystemExit, match="exists"):
        Checkpoint("r1", {"model": "fake", "n": 3}, resume=False, folder=tmp_path)
    with pytest.raises(SystemExit, match="config changed"):
        Checkpoint("r1", {"model": "other", "n": 3}, resume=True, folder=tmp_path)
    with ck.path.open("a") as f:
        f.write('{"type": "item", "key": "b", "da')  # process died mid-write
    again = Checkpoint("r1", {"model": "fake", "n": 3}, resume=True, folder=tmp_path)
    assert again.done == {"a": {"x": 1}} and again.resumed
    again.finish()
    assert not again.path.exists()
    with pytest.raises(SystemExit, match="nothing to resume"):
        Checkpoint("r1", {"model": "fake", "n": 3}, resume=True, folder=tmp_path)


# ---------------------------------------------------------------- simulator

def _sim_args(tmp_path, *extra):
    from simulator import run as sim

    return sim.parser().parse_args(["--sessions", "6", "--fault-rate", "0.5", "--shadow-rate", "0", "--seed", "5",
                                    "--data-dir", str(tmp_path / "d"), "--out", str(tmp_path / "out"), "--quiet",
                                    "--llm-delay", "0.01", *extra])


def test_simulator_is_append_only_and_resumes(tmp_path, monkeypatch):
    from simulator import run as sim

    monkeypatch.delenv("TOOL_TIMEOUT_S", raising=False)
    first = sim.run(_sim_args(tmp_path, "--run-id", "keep"))
    assert first["summary"]["outcomes"]["pass"] + first["summary"]["outcomes"]["wrong_answer"] \
        + first["summary"]["outcomes"]["infra_failure"] == 6
    before = (tmp_path / "out" / "keep.json").read_text()
    with pytest.raises(SystemExit, match="never overwritten"):
        sim.run(_sim_args(tmp_path, "--run-id", "keep"))
    assert (tmp_path / "out" / "keep.json").read_text() == before

    # crash after 3 sessions, then resume: the 3 finished sessions are not run again
    calls = []
    real = sim.run_session

    async def flaky(sess, *a, **k):
        if len(calls) == 3:
            raise KeyboardInterrupt
        calls.append(sess.n)
        return await real(sess, *a, **k)

    monkeypatch.setattr(sim, "run_session", flaky)
    with pytest.raises(KeyboardInterrupt):
        sim.run(_sim_args(tmp_path, "--run-id", "crash"))
    assert (tmp_path / "out" / "checkpoints" / "crash.jsonl").exists()
    assert not (tmp_path / "out" / "crash.json").exists()
    done_before = list(calls)
    calls.clear()
    monkeypatch.setattr(sim, "run_session", real)
    seen = []

    async def counting(sess, *a, **k):
        seen.append(sess.n)
        return await real(sess, *a, **k)

    monkeypatch.setattr(sim, "run_session", counting)
    out = sim.run(_sim_args(tmp_path, "--run-id", "crash", "--resume"))
    assert sorted(seen + done_before) == list(range(1, 7)) and not set(seen) & set(done_before)
    assert out["summary"]["sessions"] == 6 and out["resumed"]
    assert [r["session"] for r in out["sessions"]] == list(range(1, 7))
    assert not (tmp_path / "out" / "checkpoints" / "crash.jsonl").exists()


def test_simulator_default_run_ids_never_collide_and_real_models_go_to_results():
    from simulator import run as sim

    a = sim.parser().parse_args([])
    assert sim.make_run_id(a).startswith("sim_normal_phase1_fake_seed42_")
    assert sim.default_out("fake").name == "simulated"
    assert sim.default_out("ollama/llama3.2:3b").name == "results"
    with pytest.raises(SystemExit, match="run-id"):
        sim.make_run_id(sim.parser().parse_args(["--resume"]))


def test_drift_refuses_mixed_models_and_overwrites(tmp_path):
    from simulator import drift

    ref = tmp_path / "a.json"
    cur = tmp_path / "b.json"
    ref.write_text(json.dumps({"model": "fake", "sessions": []}))
    cur.write_text(json.dumps({"model": "ollama/llama3.2:3b", "sessions": []}))
    with pytest.raises(SystemExit, match="different models"):
        drift.main(["--reference", str(ref), "--current", str(cur), "--out", str(tmp_path / "d.json")])
    (tmp_path / "d.json").write_text("{}")
    with pytest.raises(SystemExit, match="never overwritten"):
        drift.main(["--reference", str(ref), "--current", str(ref), "--out", str(tmp_path / "d.json")])


# ---------------------------------------------------------------- ablation

def test_ablation_is_append_only_and_resumes(tmp_path, monkeypatch):
    from evaluation import ablation

    out = tmp_path / "abl.json"
    argv = ["--cases", "DOC_001,DOC_025", "--out", str(out), "--quiet", "--run-id", "abl"]
    ablation.main(argv)
    with pytest.raises(SystemExit, match="never overwritten"):
        ablation.main(argv)

    import evaluation.run_eval as RE
    real = ablation.run_case
    n = {"calls": 0}

    async def flaky(*a, **k):
        if n["calls"] == 3:
            raise KeyboardInterrupt
        n["calls"] += 1
        return await real(*a, **k)

    out2 = tmp_path / "abl2.json"
    argv2 = ["--cases", "DOC_001,DOC_025", "--out", str(out2), "--quiet", "--run-id", "abl2"]
    monkeypatch.setattr(ablation, "run_case", flaky)
    with pytest.raises(KeyboardInterrupt):
        ablation.main(argv2)
    n["calls"] = 0
    monkeypatch.setattr(ablation, "run_case", lambda *a, **k: (n.__setitem__("calls", n["calls"] + 1), real(*a, **k))[1])
    ablation.main(argv2 + ["--resume"])
    assert n["calls"] == 1  # 4 (arm, case) pairs, 3 checkpointed before the crash
    res = json.loads(out2.read_text())
    assert res["resumed"] and res["arms"]["single"]["n"] == 2 and res["arms"]["multi"]["n"] == 2
    assert set(res["arms"]["single"]["outcomes"]) == {"pass", "wrong_answer", "infra_failure"}
    assert RE  # imported for monkeypatch symmetry


# ---------------------------------------------------------------- judge: sheets are human work

def test_judge_sample_never_replaces_label_sheets(tmp_path):
    from evaluation import llm_judge as J

    J.main(["sample", "--model", "fake", "--n", "4", "--seed", "3", "--tag", "t", "--out", str(tmp_path)])
    sheet = tmp_path / "labels" / "t_A.csv"
    sheet.write_text(sheet.read_text().replace(",,\n", ",pass,\n", 1))
    before = sheet.read_text()
    with pytest.raises(SystemExit, match="never replaced"):
        J.main(["sample", "--model", "fake", "--n", "4", "--seed", "3", "--tag", "t", "--out", str(tmp_path)])
    assert sheet.read_text() == before
    J.main(["judge", "--samples", str(tmp_path / "samples_t.jsonl"), "--judge-model", "fake"])
    with pytest.raises(SystemExit, match="never overwritten"):
        J.main(["judge", "--samples", str(tmp_path / "samples_t.jsonl"), "--judge-model", "fake"])


def test_label_tool_saves_each_answer_and_resumes(tmp_path):
    from evaluation import llm_judge as J

    J.main(["sample", "--model", "fake", "--n", "3", "--seed", "1", "--tag", "x", "--out", str(tmp_path)])
    sheet = tmp_path / "labels" / "x_A.csv"
    answers = iter(["p", "", "x", "f", "wrong unit", "q"])  # pass, no note, invalid key, fail + note, quit
    J.label_sheet(sheet, ask=lambda _: next(answers), show=lambda *_: None)
    rows = list(csv.DictReader(sheet.open(encoding="utf-8")))
    assert [r["label"] for r in rows] == ["pass", "fail", ""] and rows[1]["notes"] == "wrong unit"
    J.label_sheet(sheet, ask=lambda _, it=iter(["p", ""]): next(it), show=lambda *_: None)
    assert J.read_labels(sheet) == {rows[0]["sample_id"]: "pass", rows[1]["sample_id"]: "fail",
                                    rows[2]["sample_id"]: "pass"}


def test_kappa_needs_complete_labels(tmp_path):
    from evaluation import llm_judge as J

    J.main(["sample", "--model", "fake", "--n", "4", "--seed", "2", "--tag", "k", "--out", str(tmp_path)])
    J.main(["judge", "--samples", str(tmp_path / "samples_k.jsonl"), "--judge-model", "fake"])
    a, b = tmp_path / "labels" / "k_A.csv", tmp_path / "labels" / "k_B.csv"
    J.label_sheet(a, ask=lambda _, it=iter(["p", ""] * 4): next(it), show=lambda *_: None)
    J.label_sheet(b, ask=lambda _, it=iter(["p", "", "q"]): next(it), show=lambda *_: None)
    args = ["kappa", "--verdicts", str(tmp_path / "verdicts_k.json"), "--labels", str(a), str(b)]
    with pytest.raises(SystemExit, match="incomplete"):
        J.main(args + ["--out", str(tmp_path / "k1.json")])
    J.main(args + ["--out", str(tmp_path / "k2.json"), "--allow-incomplete"])
    rep = json.loads((tmp_path / "k2.json").read_text())
    assert rep["complete"] is False and rep["meets_target"] is False and "INCOMPLETE" in rep["note"]


# ---------------------------------------------------------------- user study (C3) + C1 manual baseline

def _write(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def test_sus_score():
    from evaluation.user_study import sus_score

    assert sus_score([5, 1] * 5) == 100.0 and sus_score([1, 5] * 5) == 0.0 and sus_score([3] * 10) == 50.0
    with pytest.raises(ValueError):
        sus_score([3] * 9)


def test_user_study_report_and_validation(tmp_path):
    from evaluation import user_study as U

    U.main(["template", "--dir", str(tmp_path)])
    sessions = []
    for t in range(1, 6):
        for task in U.APP_TASKS:
            sessions.append({"tester": f"T{t}", "background": "student", "mode": "app", "task": task,
                             "success": "yes" if task != "5" or t > 1 else "partly", "seconds": 60 + t,
                             "asked_help": "no", "quote": "due 2026-12-19, nice" if task == "1" else ""})
        sessions.append({"tester": f"T{t}", "mode": "manual", "task": "A", "seconds": 300, "found": 2,
                         "false_alarms": 1})
    sus = [{"tester": f"T{t}", **{f"q{i}": (4 if i % 2 else 2) for i in range(1, 11)}} for t in range(1, 6)]
    _write(tmp_path / "sessions.csv", U.SESSION_FIELDS, sessions)
    _write(tmp_path / "sus.csv", U.SUS_FIELDS, sus)
    out = tmp_path / "r.json"
    U.main(["report", "--sessions", str(tmp_path / "sessions.csv"), "--sus", str(tmp_path / "sus.csv"),
            "--model", "ollama/llama3.2:3b", "--out", str(out)])
    rep = json.loads(out.read_text())
    assert rep["kind"] == "human" and rep["meets_c3_min_testers"] and rep["sus"]["mean"] == 75.0
    assert rep["app_tasks"]["5"]["success_rate"] == 0.9
    assert rep["c1_manual_baseline"]["A"]["recall"] == round(2 / 3, 3)
    with pytest.raises(SystemExit, match="never overwritten"):
        U.main(["report", "--sessions", str(tmp_path / "sessions.csv"), "--sus", str(tmp_path / "sus.csv"),
                "--model", "m", "--out", str(out)])

    # only 4 testers: reported honestly as not meeting the bar
    _write(tmp_path / "s4.csv", U.SESSION_FIELDS, [r for r in sessions if r["tester"] != "T5"])
    _write(tmp_path / "u4.csv", U.SUS_FIELDS, sus[:4])
    U.main(["report", "--sessions", str(tmp_path / "s4.csv"), "--sus", str(tmp_path / "u4.csv"), "--model", "m",
            "--out", str(tmp_path / "r4.json")])
    assert json.loads((tmp_path / "r4.json").read_text())["meets_c3_min_testers"] is False

    bad = [dict(sessions[0], tester="Alice"), dict(sessions[1], quote="mail me at a@b.com"),
           dict(sessions[2], success="maybe"), {"tester": "T9", "mode": "manual", "task": "A", "seconds": 10,
                                                 "found": 7, "false_alarms": 0}]
    errs = U.validate(bad, [{"tester": "T1", "q1": "6"}])
    text = "\n".join(errs)
    for needle in ("no names", "personal data", "yes, partly or no", "answer key", "q1..q10"):
        assert needle in text


def test_user_study_template_never_overwrites(tmp_path):
    from evaluation import user_study as U

    (tmp_path / "sessions.csv").write_text("tester\nT1\n")
    U.main(["template", "--dir", str(tmp_path)])
    assert (tmp_path / "sessions.csv").read_text() == "tester\nT1\n" and (tmp_path / "sus.csv").exists()


def test_drift_report_records_the_command_that_made_it(tmp_path):
    from simulator import drift

    sim = "results/simulated/sim_normal_phase{}_fake_seed42.json"
    out = tmp_path / "d.json"
    drift.main(["--reference", sim.format(1), "--current", sim.format(2), "--out", str(out)])
    rep = json.loads(out.read_text())
    assert rep["command"].startswith("python -m simulator.drift --reference") and rep["model"] == "fake"
    committed = json.loads(open("results/simulated/drift_fake_seed42.json").read())
    assert {k: rep[k] for k in ("psi", "ks", "drift_detected")} == {k: committed[k] for k in ("psi", "ks", "drift_detected")}
