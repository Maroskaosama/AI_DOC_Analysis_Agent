"""Task B1/B2: the generator is reproducible, its planted defects are found by the real tools, and the
committed dev cases match what the generator and case builder produce."""
import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from common.schemas import CompareDocumentsInput, ExtractFieldsInput, FindingType
from evaluation import build_cases, generate
from mcp_server import tools

DEV = generate.DATASET / "dev"


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_same_seed_gives_the_same_files(tmp_path):
    a, b = generate.generate("dev", 42, tmp_path / "a"), generate.generate("dev", 42, tmp_path / "b")
    assert a == b
    assert _files(tmp_path / "a") == _files(tmp_path / "b")


def test_a_different_seed_gives_different_documents(tmp_path):
    generate.generate("dev", 42, tmp_path / "a")
    generate.generate("dev", 43, tmp_path / "b")
    assert (tmp_path / "a/S02/inv_02.pdf").read_bytes() != (tmp_path / "b/S02/inv_02.pdf").read_bytes()


def test_committed_dev_documents_regenerate_from_the_seed(tmp_path):
    generate.generate("dev", 42, tmp_path / "docs")
    assert _files(tmp_path / "docs") == _files(DEV / "docs"), "run: make dataset"


def test_committed_cases_match_the_builder():
    built = build_cases.build_dev()
    committed = [json.loads(line) for line in (DEV / "cases.jsonl").read_text().splitlines()]
    assert committed == json.loads(json.dumps(built)), "run: make dataset"


def test_cases_follow_the_case_format():
    cases = [json.loads(line) for line in (DEV / "cases.jsonl").read_text().splitlines()]
    assert len(cases) == 30 and len({c["case_id"] for c in cases}) == 30
    hard = [c for c in cases if {"edge", "adversarial"} & set(c["tags"])]
    assert len(hard) >= 0.2 * len(cases)
    assert {c["scenario"] for c in cases} == {"qa", "invoice_comparison", "extraction", "requirement_check"}
    names = {p.name for p in (DEV / "docs").rglob("*") if p.suffix in (".pdf", ".docx", ".xlsx")}
    params = {"extract_fields": set(ExtractFieldsInput.model_fields), "calculate_totals": {"doc_id"},
              "compare_documents": set(CompareDocumentsInput.model_fields), "check_requirements": set(),
              "search_document": set()}
    for c in cases:
        assert set(c) == {"case_id", "split", "scenario", "tags", "state", "conversation", "expected_tool_calls",
                          "expected_result", "expected_escalation"}
        assert set(c["state"]["documents"]) <= names
        for f in c["expected_result"].get("findings", []):
            FindingType(f)  # exact FindingType names
        for call in c["expected_tool_calls"]:
            assert set(call["params"]) <= params[call["name"]], call


@pytest.mark.parametrize("set_id", [s.set_id for s in generate.DEV_SETS if s.contract is None])
def test_planted_defects_are_found_by_the_tools(isolated_settings, set_id):
    """Fake-model extraction + the real calculate_totals / compare_documents report exactly the expected findings."""
    truth = generate.load_truth("dev", set_id)
    user = "u_" + set_id.lower()
    folder = isolated_settings / "uploads" / user
    folder.mkdir(parents=True)
    ids = {}
    for name, doc in truth["documents"].items():
        shutil.copy(DEV / "docs" / set_id / name, folder / name)
        ids[name] = tools.parse_document({"user_id": user, "filename": name}).data["doc_id"]
        out = tools.extract_fields({"user_id": user, "doc_id": ids[name], "kind": doc["kind"]}).data
        assert out["valid"] and out["fields"]["total"] == doc["fields"]["total"]
        assert len(out["fields"]["lines"]) == len(doc["fields"]["lines"])
    for c in truth["comparisons"]:
        r = tools.compare_documents({"user_id": user, "left_doc_id": ids[c["left"]], "right_doc_id": ids[c["right"]]})
        assert Counter(f["type"] for f in r.data["findings"]) == Counter(f["type"] for f in c["findings"])
        assert r.data["total_basis"] == c["total_basis"]
    for t in truth["totals"]:
        r = tools.calculate_totals({"user_id": user, "doc_id": ids[t["file"]]})
        assert Counter(f["type"] for f in r.data["findings"]) == Counter(f["type"] for f in t["findings"])


def test_receipt_without_vat_is_not_a_total_mismatch():
    truth = generate.load_truth("dev", "S09")
    (cmp,) = truth["comparisons"]
    assert cmp["total_basis"] == "total before tax" and cmp["findings"] == []


def test_every_frozen_defect_type_is_planted_somewhere():
    planted = {f["type"] for s in generate.DEV_SETS if s.contract is None
               for c in generate.load_truth("dev", s.set_id)["comparisons"] + generate.load_truth("dev", s.set_id)["totals"]
               for f in c["findings"]}
    assert planted >= {"unit_price_mismatch", "quantity_mismatch", "total_mismatch", "supplier_mismatch",
                       "currency_mismatch", "po_reference_mismatch", "missing_line", "extra_line", "arithmetic_error"}
