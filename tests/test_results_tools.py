"""The generated results page, the final held-out run and the environment record."""
import json
from pathlib import Path

import pytest

from scripts import final_eval, record_environment, results_report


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


