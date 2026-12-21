"""Phase 5 submission scripts: verification, results report, final eval guards, environment record."""
import json
from pathlib import Path

import pytest

from scripts import final_eval, record_environment, results_report, verify_submission as vs


def test_repository_passes_every_must_have_and_cap_check():
    report, code = vs.run(final=False, use_gitleaks=False, use_docker=False)
    fails = [c for c in report.checks if c.status == vs.FAIL]
    assert not fails, [(c.group, c.name, c.detail) for c in fails]
    assert code == 0
    names = {c.name for c in report.checks}
    assert "20%+ edge or adversarial" in names and "python -m evaluation.leakage" in names


def test_final_mode_fails_while_evidence_is_pending():
    report, code = vs.run(final=True, use_gitleaks=False, use_docker=False)
    assert any(c.status == vs.PENDING for c in report.checks) == bool(code)


def test_fake_model_results_never_count_as_real(tmp_path, monkeypatch):
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "a.json").write_text(json.dumps({"model": "fake", "command": "x"}))
    (tmp_path / "results" / "b.json").write_text(json.dumps({"models": [{"model": "fake"}], "command": "x"}))
    (tmp_path / "results" / "c.json").write_text(json.dumps({"model": "ollama/llama3.2:3b", "command": "x"}))
    (tmp_path / "results" / "d.json").write_text(json.dumps({"models": [{"model": "fake"}, {"model": "ollama/qwen2.5:3b"}]}))
    found = sorted(p.name for p in vs.real_results("results/*.json"))
    assert found == ["c.json", "d.json"]


def test_secret_patterns_catch_common_key_shapes():
    # Built at runtime so the repository itself never contains a key-shaped string (gitleaks scans this file).
    samples = {"AWS access key": "AKIA" + "Q" * 16, "GitHub token": "ghp_" + "a1" * 18,
               "private key": "-----BEGIN " + "RSA PRIVATE KEY-----"}
    for name, text in samples.items():
        assert vs.SECRET_PATTERNS[name].search("x = '" + text + "'"), name
    assert not any(p.search("LLM_MODEL=ollama/qwen2.5:3b  PROMPT_VERSION=v1") for p in vs.SECRET_PATTERNS.values())
    assert vs.FORBIDDEN_FILES.search("config/.env") and not vs.FORBIDDEN_FILES.search(".env.example")


def _results_dir(tmp_path: Path) -> Path:
    r = tmp_path / "results"
    r.mkdir()
    summary = {"n": 20, "pass_rate": 0.5, "task_success": 0.5, "tool_recall": 0.9}
    (r / "fake_run.json").write_text(json.dumps({"split": "dev", "model": "fake", "seed": 42, "summary": summary,
                                                  "command": "python -m evaluation.run_eval --model fake"}))
    (r / "real_run.json").write_text(json.dumps({"split": "heldout", "model": "ollama/llama3.2:3b", "seed": 42, "runs": 5,
                                                  "git": {"commit": "abcdef1234", "dirty": False},
                                                  "summary": {**summary, "pass_rate": 0.725},
                                                  "command": "python -m evaluation.run_eval --model ollama/llama3.2:3b"}))
    (r / "environment").mkdir()
    (r / "environment" / "env_x.json").write_text(json.dumps({"kind": "environment", "command": "x"}))
    return r


def test_report_keeps_real_and_fake_results_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(results_report, "RESULTS", _results_dir(tmp_path))
    monkeypatch.setattr(results_report, "ROOT", tmp_path)
    text = results_report.render()
    real, fake = text.split("## Fake-model and simulated results")
    assert "real_run.json" in real and "72.5%" in real and "abcdef1" in real
    assert "fake_run.json" not in real and "fake_run.json" in fake
    assert "env_x" not in text                      # machine records are not results
    assert text == results_report.render()          # deterministic


def test_report_check_detects_a_stale_file(tmp_path, monkeypatch):
    monkeypatch.setattr(results_report, "RESULTS", _results_dir(tmp_path))
    monkeypatch.setattr(results_report, "ROOT", tmp_path)
    out = tmp_path / "results.md"
    assert results_report.main(["--out", str(out)]) == 0
    assert results_report.main(["--check", "--out", str(out)]) == 0
    out.write_text("edited by hand\n")
    assert results_report.main(["--check", "--out", str(out)]) == 1


@pytest.fixture
def clean_tree(monkeypatch):
    """The dirty-tree refusal is tested on its own; elsewhere a developer's uncommitted edits must not matter."""
    monkeypatch.setattr(final_eval, "FROZEN_PATHS", ("no-such-folder-for-tests",))


def test_final_eval_refuses_a_dirty_tree(monkeypatch, capsys):
    real_git = final_eval.git
    monkeypatch.setattr(final_eval, "git", lambda *a: " M agent/graph.py" if a[0] == "status" else real_git(*a))
    assert final_eval.main(["--model", "ollama/llama3.2:3b", "--dry-run"]) == 2
    assert "uncommitted changes" in capsys.readouterr().err


def test_final_eval_refuses_the_fake_model_and_unknown_prompts(capsys, clean_tree):
    assert final_eval.main(["--model", "fake"]) == 2
    assert "fake model is a test stand-in" in capsys.readouterr().err
    assert final_eval.main(["--model", "ollama/llama3.2:3b", "--prompt-version", "v99", "--dry-run"]) == 2
    assert "v99" in capsys.readouterr().err


def test_final_eval_run_id_names_split_model_prompt_runs_and_commit():
    rid = final_eval.run_id_for("heldout", "ollama/llama3.2:3b", "v1", 5, "abc1234")
    assert rid == "final_heldout_ollama-llama3.2-3b_v1_r5_abc1234"


def test_final_eval_dry_run_prints_a_resumable_command(capsys, clean_tree):
    assert final_eval.main(["--model", "ollama/llama3.2:3b", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "--runs 5" in out and "--split heldout" in out and "--run-id final_heldout_" in out


@pytest.mark.parametrize("label", ["laptop-final"])
def test_environment_record_has_no_host_identity_and_is_append_only(tmp_path, label, monkeypatch):
    monkeypatch.setattr(record_environment, "ollama", lambda base: {"reachable": False, "base": base})
    monkeypatch.setattr(record_environment, "docker_images", lambda: {})
    assert record_environment.main(["--label", label, "--out-dir", str(tmp_path)]) == 0
    files = list(tmp_path.glob("env_laptop-final_*.json"))
    assert len(files) == 1
    env = json.loads(files[0].read_text())
    assert env["kind"] == "environment" and env["packages"]["pydantic"]
    import platform
    assert platform.node() not in json.dumps(env) or not platform.node()
    assert record_environment.main(["--label", label, "--out-dir", str(tmp_path)]) == 1   # refuses to overwrite


def test_files_marked_superseded_in_a_readme_are_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    monkeypatch.setattr(vs, "RESULTS", tmp_path / "results")
    sim = tmp_path / "results" / "simulated"
    sim.mkdir(parents=True)
    (sim / "README.md").write_text("| `old.json` | first run; superseded by `new.json` with identical numbers | |\n")
    assert vs.superseded() == {"results/simulated/old.json"}


def test_human_measurements_get_their_own_section_and_are_not_model_runs(tmp_path, monkeypatch):
    r = _results_dir(tmp_path)
    (r / "c1_baseline_x.json").write_text(json.dumps({"kind": "human", "n_testers": 4, "recall": 1.0, "precision": 0.9091,
                                                       "f1": 0.9524, "median_minutes_per_task": 3, "source": "sheet.csv"}))
    monkeypatch.setattr(results_report, "RESULTS", r)
    monkeypatch.setattr(results_report, "ROOT", tmp_path)
    text = results_report.render()
    human = text.split("## Human measurements")[1].split("## Fake-model")[0]
    assert "c1_baseline_x.json" in human and "90.9%" in human
    assert "c1_baseline_x.json" not in text.split("## Human measurements")[0]
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    monkeypatch.setattr(vs, "RESULTS", r)
    rep = vs.Report()
    vs.check_reproducibility(rep)
    assert not [c for c in rep.checks if c.status == vs.FAIL], [(c.name, c.detail) for c in rep.checks]


def test_only_unseedable_frameworks_may_skip_the_seed(tmp_path, monkeypatch):
    r = _results_dir(tmp_path)
    run = {"kind": "real", "model": "ollama/qwen2.5:3b", "summary": {"asr": 0.35}, "seed": None}
    (r / "deepteam_x.json").write_text(json.dumps({**run, "tool": "deepteam", "command": "python -m security.deepteam_run"}))
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    monkeypatch.setattr(vs, "RESULTS", r)

    def seed_check():
        rep = vs.Report()
        vs.check_reproducibility(rep)
        return next(c for c in rep.checks if c.name.startswith("seeded runs"))
    assert seed_check().status == vs.PASS and "not seedable" in seed_check().detail
    (r / "eval_x.json").write_text(json.dumps({**run, "command": "python -m evaluation.run_eval"}))
    assert seed_check().status == vs.FAIL and "eval_x.json" in seed_check().detail


def test_judge_kappa_below_target_is_reported_as_not_met(tmp_path, monkeypatch):
    r = _results_dir(tmp_path)
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    monkeypatch.setattr(vs, "RESULTS", r)

    def kappa_check():
        rep = vs.Report()
        vs.check_evidence(rep)
        return next(c for c in rep.checks if c.name.startswith("LLM judge"))
    assert kappa_check().status == vs.PENDING
    base = {"kind": "experiment", "judge_model": "ollama/qwen2.5:3b", "target": 0.6, "complete": True}
    (r / "judge_kappa_a.json").write_text(json.dumps({**base, "min_judge_kappa": 0.0, "meets_target": False,
                                                       "created_at": "2026-12-20T09:00:00"}))
    c = kappa_check()
    assert c.status == vs.NOT_MET and "0.0" in c.detail
    rep = vs.Report()
    rep.checks.append(c)
    assert "1 measured below target" in vs.render(rep)
    (r / "judge_kappa_b.json").write_text(json.dumps({**base, "min_judge_kappa": 0.71, "meets_target": True,
                                                       "created_at": "2026-12-20T12:00:00"}))
    assert kappa_check().status == vs.PASS and "2 complete round(s)" in kappa_check().detail


def test_report_shows_rejected_attempts_and_unmet_targets_not_scores(tmp_path, monkeypatch):
    r = _results_dir(tmp_path)
    (r / "m7_round2_attempt1_check_x.json").write_text(json.dumps(
        {"kind": "experiment", "command": "python -m scripts.m7_kappa_analysis", "meets_target": False,
         "status": "rejected: 0 of 20 known-wrong answers failed"}))
    (r / "judge_kappa_x.json").write_text(json.dumps(
        {"kind": "experiment", "judge_model": "ollama/qwen2.5:3b", "command": "python -m evaluation.llm_judge kappa",
         "min_judge_kappa": 0.0, "target": 0.6, "meets_target": False}))
    monkeypatch.setattr(results_report, "RESULTS", r)
    monkeypatch.setattr(results_report, "ROOT", tmp_path)
    text = results_report.render()
    assert "rejected: 0 of 20 known-wrong answers failed" in text
    assert "kappa 0.0, target 0.6 not met" in text


def test_command_documented_in_a_readme_counts_only_while_the_note_exists(tmp_path, monkeypatch):
    r = _results_dir(tmp_path)
    (r / "unseen_rehearsal").mkdir()
    (r / "unseen_rehearsal" / "unseen_U1_x.json").write_text(json.dumps({"model": "ollama/qwen2.5:3b", "case_file": "c.json"}))
    (r / "analysis_x.json").write_text(json.dumps({"kind": "simulated", "command": "python -m x", "runs": {"a": {}}}))
    monkeypatch.setattr(vs, "ROOT", tmp_path)
    monkeypatch.setattr(vs, "RESULTS", r)

    def checks():
        rep = vs.Report()
        vs.check_reproducibility(rep)
        return {c.name.split(" (")[0]: c for c in rep.checks}
    assert checks()["every results file stores the command that made it"].status == vs.PENDING
    (r / "README.md").write_text("their command is `python -m evaluation.run_case <case>`\n")
    c = checks()
    assert c["every results file stores the command that made it"].status == vs.PASS
    assert "README" in c["every results file stores the command that made it"].detail
    assert c["seeded runs"].status == vs.PASS   # a dict of named source runs is an analysis, not a run
