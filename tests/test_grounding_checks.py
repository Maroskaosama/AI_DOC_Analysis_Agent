"""The two code checks added after RCA 0007 (ADR 0005 option A), and their dev false-positive tests.

Only dev cases and dev documents are used: the held-out split is never read to build or tune a check.
"""
import json
import shutil
from decimal import Decimal

import pytest

from common.config import get_settings
from document_processing import structured
from evaluation import run_eval
from mcp_server import tools
from mcp_server.business import requirement_number_clash
from mcp_server.retrieval import search

DEV = run_eval.DATASET / "dev"


def _cases(scenario: str) -> list[dict]:
    return [c for c in map(json.loads, (DEV / "cases.jsonl").read_text().splitlines()) if c["scenario"] == scenario]


def _upload(user: str, name: str) -> str:
    path = next((DEV / "docs").rglob(name))
    dest = get_settings().upload_dir / user / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    r = tools.parse_document({"user_id": user, "filename": path.name})
    assert r.ok, r.error
    return r.data["doc_id"]


@pytest.mark.parametrize("req,ev,clash", [
    ("deliver all goods within 14 days", "shall deliver all goods within 30 days of the order date", True),
    ("payment within 45 days of receipt", "pay each invoice within 45 days of receipt", False),
    ("equipment has a 12 month warranty", "a warranty of 12 months", False),
    ("late payments incur 2% monthly interest", "interest of 1.5 % per month", True),
    ("termination needs 90 days written notice", "the supplier must insure the goods", False),   # no number: no claim
    ("the supplier must hold an ISO 9001 certificate", "within 30 days", False),                 # requirement has none
])
def test_requirement_number_clash(req, ev, clash):
    assert bool(requirement_number_clash(req, ev)) is clash


def test_clash_reports_the_numbers():
    assert requirement_number_clash("within 14 days", "30 days and 90 days") == [
        (Decimal("14"), "day", [Decimal("30"), Decimal("90")])]


def test_dev_false_positives_number_check(isolated_settings):
    """Every dev requirement expected "satisfied" (or unclear) gets no clash from the evidence the tool sends the
    model; the dev requirements that the contract contradicts with a number do clash."""
    clashed, satisfied = [], 0
    for c in _cases("requirement_check"):
        user = c["state"]["user_id"]
        for name in c["state"]["documents"]:
            _upload(user, name)
        for req in c["expected_result"]["requirements"]:
            ev = "\n".join(h.text for h in search(get_settings().db_path, user, req["text"], 3))
            if requirement_number_clash(req["text"], ev):
                clashed.append((c["case_id"], req["status"]))
            satisfied += "satisfied" in req["status"]
    assert satisfied >= 12
    assert all(status == ["not_satisfied"] for _, status in clashed), clashed
    assert ("DOC_023", ["not_satisfied"]) in clashed


def test_dev_false_positives_identifier_reading(isolated_settings):
    """On every dev extraction document the identifiers read from the text equal the ground truth, and a field
    the ground truth expects as missing is never filled."""
    for c in _cases("extraction"):
        user = c["state"]["user_id"]
        (name,) = c["state"]["documents"]
        doc = _upload(user, name)
        text = tools._dedupe_text(tools._doc_chunks(get_settings(), user, doc))
        printed = structured.labelled_text_fields(text)
        expected = c["expected_result"]["extracted"]
        for field in structured.TEXT_FIELDS:
            if field in printed and field in expected:
                assert printed[field] == expected[field], (c["case_id"], field)
            if expected.get(field) is None and field in expected:
                assert field not in printed, (c["case_id"], field)


@pytest.mark.parametrize("value,ok", [("INV-2376", True), ("GRN-857", True), ("for services rendered", False),
                                      ("Summary", False), ("2026/117", True)])
def test_identifier_shape(value, ok):
    assert structured.looks_like_identifier(value) is ok
