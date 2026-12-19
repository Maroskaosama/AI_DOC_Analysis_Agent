"""New experiment runs never overwrite earlier results or prompt versions, and model comparisons only compare
runs made with the same code."""
import json

import pytest

from agent import graph
from evaluation import compare_models, exemplars, recall_at_k, run_eval


@pytest.fixture
def runner_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("PROMPT_VERSION", raising=False)
    monkeypatch.delenv("LLM_API_BASE", raising=False)
    monkeypatch.setattr(graph, "_MCP_SERVER", None)
    monkeypatch.setattr(graph, "_GRAPH", None)
    return tmp_path / "results"


def test_an_eval_run_never_replaces_an_existing_results_file(runner_env):
    out = runner_env
    argv = ["--cases", "DOC_002", "--out", str(out), "--quiet", "--run-id", "keep"]
    assert run_eval.main(argv) == 0
    before = (out / "keep.json").read_text()
    with pytest.raises(SystemExit, match="never overwritten"):
        run_eval.main(argv)
    assert (out / "keep.json").read_text() == before
    assert not run_eval.checkpoint_path(out, "keep").exists()     # refused before anything was written
    assert run_eval.main(argv + ["--overwrite"]) == 0


def test_refuse_overwrite(tmp_path):
    p = tmp_path / "r.json"
    run_eval.refuse_overwrite(p)              # nothing there yet: fine
    p.write_text("{}")
    with pytest.raises(SystemExit):
        run_eval.refuse_overwrite(p)
    run_eval.refuse_overwrite(p, overwrite=True)


def _result(tmp, name, commit="abc", dirty=False):
    p = tmp / f"{name}.json"
    rows = [{"case_id": "DOC_001", "scenario": "qa", "tags": [], "pass": True, "task_success": True, "routing_ok": True,
             "escalation_correct": True, "tool_recall": 1.0, "tool_precision": 1.0, "param_accuracy": None,
             "latency_s": 1.0, "tokens_used": 1, "plan_source": "template", "hallucinated": None}]
    from evaluation.scoring import summarize

    p.write_text(json.dumps({"run_id": name, "model": name, "split": "dev", "seed": 42, "prompt_version": "v1",
                             "runs": 1, "n_cases": 1, "git": {"commit": commit, "dirty": dirty},
                             "summary": summarize(rows), "cases": rows}))
    return p


def test_a_fair_comparison_needs_the_same_commit_and_clean_code(tmp_path):
    compare_models.compare([_result(tmp_path, "a"), _result(tmp_path, "b")])
    with pytest.raises(SystemExit, match="same code"):
        compare_models.compare([_result(tmp_path, "a"), _result(tmp_path, "b", commit="def")])
    with pytest.raises(SystemExit, match="uncommitted"):
        compare_models.compare([_result(tmp_path, "a"), _result(tmp_path, "b", dirty=True)])
    compare_models.compare([_result(tmp_path, "a"), _result(tmp_path, "b", commit="def")], allow_mixed_commits=True)


def test_compare_models_reuses_a_finished_run_at_the_same_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(run_eval, "short_commit", lambda: "abc1234")
    done = tmp_path / "models_dev_ollama-a_abc1234.json"
    done.write_text("{}")
    monkeypatch.setattr(compare_models, "run_eval_or_exit", lambda *a, **k: pytest.fail("must not rerun"))
    assert compare_models.run_model("ollama/a", "dev", 42, "", 1, tmp_path) == done


def test_exemplars_build_the_next_prompt_version_instead_of_replacing_one(tmp_path, monkeypatch):
    prompts = tmp_path / "prompts"
    for v in ("v1", "v2"):
        (prompts / v).mkdir(parents=True)
        (prompts / v / "answer.md").write_text("ANSWER\n")
    monkeypatch.setattr(exemplars, "PROMPTS", prompts)
    monkeypatch.setattr(exemplars, "OUT", tmp_path / "ex")
    src = tmp_path / "dev.json"
    src.write_text(json.dumps({"split": "dev", "model": "fake", "cases": []}))
    with pytest.raises(SystemExit, match="already exists"):
        exemplars.main(["--from", str(src), "--version", "v2"])
    assert exemplars.main(["--from", str(src)]) == 0
    assert (prompts / "v3" / "answer.md").exists() and (prompts / "v2" / "answer.md").read_text() == "ANSWER\n"


def test_recall_never_replaces_the_committed_numbers(tmp_path, monkeypatch):
    out = tmp_path / "recall.json"
    out.write_text("{}")
    monkeypatch.setattr(recall_at_k, "run", lambda embed: pytest.fail("refused before running"))
    with pytest.raises(SystemExit, match="never overwritten"):
        recall_at_k.main(["--out", str(out)])
