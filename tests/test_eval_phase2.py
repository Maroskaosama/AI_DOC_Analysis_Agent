"""Phase 2 experiments: recall@k (C6), model comparison (C2), exemplars + held-out before/after (C7),
and the CI gate (C9). Fake model only; the real-model numbers come from the same scripts on Ollama."""
import json
from pathlib import Path

import pytest

from evaluation import compare_models, exemplars, leakage, learning, recall_at_k, run_eval

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- recall@k (C6)

def test_thirty_labelled_queries_regenerate_from_the_ground_truth():
    built = recall_at_k.build_queries()
    assert recall_at_k.load_queries() == built, "run: python -m evaluation.recall_at_k --write-queries"
    assert len(built) == 30 and len({q["query"] for q in built}) == 30
    styles = {s: sum(q["style"] == s for q in built) for s in ("literal", "paraphrase")}
    assert styles["literal"] >= 10 and styles["paraphrase"] >= 10


def test_recall_at_k_reproduces_the_committed_numbers(isolated_settings):
    committed = json.loads((ROOT / "results" / "recall_at_k.json").read_text())
    result = recall_at_k.run("ngram")
    for name in ("bm25", "dense", "hybrid"):
        for k in ("recall@1", "recall@3", "recall@5", "mrr"):
            assert result["retrievers"][name][k] == committed["retrievers"][name][k], (name, k)
    assert all(q["relevant"] for q in result["queries"])   # every label points at a real chunk


def test_rrf_and_first_hit():
    assert recall_at_k.rrf(["a", "b"], ["b", "c"])[0] == "b"   # in both lists beats first in one
    assert recall_at_k.first_hit(["x", "y", "z"], {"z"}) == 3 and recall_at_k.first_hit(["x"], {"q"}) is None
    s = recall_at_k.summarize([1, 2, None, 6])
    assert s["recall@1"] == 0.25 and s["recall@3"] == 0.5 and s["recall@5"] == 0.5 and s["mrr"] == round((1 + 0.5 + 1 / 6) / 4, 4)


# ---------------------------------------------------------------- model comparison (C2)

def _run(tmp: Path, model: str, cases=("DOC_001", "DOC_002"), ts=1.0, prompt="v1", split="dev") -> Path:
    rows = [{"case_id": c, "scenario": "qa", "tags": ["normal"], "pass": True, "task_success": True, "routing_ok": True,
             "escalation_correct": True, "tool_recall": 1.0, "tool_precision": 1.0, "param_accuracy": None,
             "latency_s": 2.0, "tokens_used": 100, "plan_source": "model", "hallucinated": False} for c in cases]
    from evaluation.scoring import summarize

    s = summarize(rows)
    s["task_success"] = ts
    p = tmp / f"{model.replace('/', '-')}_{prompt}.json"
    p.write_text(json.dumps({"run_id": p.stem, "model": model, "split": split, "seed": 42, "prompt_version": prompt,
                             "runs": 1, "n_cases": len(cases), "git": {"commit": "abc"}, "summary": s, "cases": rows}))
    return p


def test_model_comparison_table(tmp_path):
    cmp = compare_models.compare([_run(tmp_path, "ollama/a", ts=0.9), _run(tmp_path, "ollama/b", ts=0.6)])
    assert [m["model"] for m in cmp["models"]] == ["ollama/a", "ollama/b"]
    assert cmp["models"][0]["task_success"] == 0.9 and cmp["n_cases"] == 2
    md = compare_models.markdown(cmp)
    assert "| ollama/a | 100% | 90% |" in md and "$/task" in md


def test_model_comparison_refuses_unlike_runs(tmp_path):
    with pytest.raises(SystemExit):
        compare_models.compare([_run(tmp_path, "a"), _run(tmp_path, "b", cases=("DOC_001",))])
    with pytest.raises(SystemExit):
        compare_models.compare([_run(tmp_path, "a"), _run(tmp_path, "b", prompt="v2")])


# ---------------------------------------------------------------- exemplars and learning (C7)

def test_committed_v2_prompts_regenerate_from_the_baseline(tmp_path, monkeypatch):
    base = json.loads((ROOT / "results" / "baseline.json").read_text())
    exs = exemplars.build(base)
    committed = json.loads((ROOT / "evaluation" / "exemplars" / "v2.json").read_text())
    assert exs == committed["exemplars"], "run: make exemplars"
    assert exs and all(e["source_case"].startswith("DOC_") for e in exs)
    for f in sorted((ROOT / "agent" / "prompts" / "v1").glob("*.md")):
        v2 = (ROOT / "agent" / "prompts" / "v2" / f.name).read_text()
        assert v2.startswith(f.read_text().rstrip("\n")), f"{f.name}: v2 must extend v1, not edit it"
        assert v2 == f.read_text() or "Lessons from earlier mistakes" in v2


def test_exemplars_refuse_heldout_results(tmp_path):
    with pytest.raises(SystemExit):
        exemplars.build({"split": "heldout", "cases": []})
    with pytest.raises(SystemExit):
        exemplars.build({"split": "dev", "cases": [{"case_id": "HO_001", "pass": False}]})


def test_learning_reports_heldout_only(tmp_path):
    b, a = _run(tmp_path, "m", ts=0.5, split="heldout"), _run(tmp_path, "m", ts=0.75, prompt="v2", split="heldout")
    r = learning.before_after(json.loads(b.read_text()), json.loads(a.read_text()))
    assert r["metrics"]["task_success"] == {"before": 0.5, "after": 0.75, "delta": 0.25}
    with pytest.raises(SystemExit):
        learning.before_after(json.loads(_run(tmp_path, "m").read_text()), json.loads(a.read_text()))


@pytest.mark.anyio
async def test_prompt_v2_runs_through_the_agent(isolated_settings, monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION", "v2")
    from common.config import get_settings

    get_settings.cache_clear()
    (case,) = run_eval.load_cases("dev", ["DOC_025"])
    files = run_eval.index_files(run_eval.DATASET / "dev" / "docs")
    run_eval.configure("fake", isolated_settings, "inprocess", "v2")
    row, _ = await run_eval.run_case(case, files)
    assert get_settings().prompt_version == "v2" and row["pass"]


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------- CI gate (C9)

@pytest.mark.anyio
async def test_gate_blocks_a_deliberately_broken_comparison(isolated_settings, monkeypatch):
    """The CI gate is real: break one business rule (compare_documents stops reporting price
    differences) and the dev run falls more than 5 points below results/baseline.json."""
    from mcp_server import business

    real = business.compare
    monkeypatch.setattr(business, "compare", lambda *a, **k: {
        **(out := real(*a, **k)), "findings": [f for f in out["findings"] if getattr(f, "type", None) != "unit_price_mismatch"]})
    files = run_eval.index_files(run_eval.DATASET / "dev" / "docs")
    run_eval.configure("fake", isolated_settings, "inprocess")
    rows = [(await run_eval.run_case(c, files))[0] for c in run_eval.load_cases("dev")
            if c["scenario"] == "invoice_comparison"]
    from evaluation.scoring import summarize

    broken = summarize(rows)["task_success"]
    base = json.loads((ROOT / "results" / "baseline.json").read_text())["summary"]["by_scenario"]["invoice_comparison"]
    assert broken < base["task_success"] - run_eval.GATE_MAX_DROP


def test_leakage_check_is_clean():
    assert leakage.main() == 0
