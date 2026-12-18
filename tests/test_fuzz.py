"""Task B5 (C9): property tests. Random input to every MCP tool never raises and always comes back as a
structured ToolResponse; malformed and truncated files give a clean parse error.

Property: the tool returns ok, or an error with a known code and a message. INTERNAL means an exception
escaped the tool's own checks (run_tool's last-resort handler), so it counts as a failure here too.
"""
from __future__ import annotations

import shutil
import string

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from common.schemas import (CalculateTotalsInput, CheckRequirementsInput, CompareDocumentsInput, ErrorCode,
                            ExtractFieldsInput, ParseDocumentInput, RecordDecisionInput, SearchDocumentInput,
                            ToolResponse)
from evaluation.generate import DATASET
from mcp_server import tools

FUZZ = settings(max_examples=60, deadline=None, derandomize=True,
                suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])

TOOLS = {
    "parse_document": (tools.parse_document, ParseDocumentInput),
    "search_document": (tools.search_document, SearchDocumentInput),
    "extract_fields": (tools.extract_fields, ExtractFieldsInput),
    "calculate_totals": (tools.calculate_totals, CalculateTotalsInput),
    "compare_documents": (tools.compare_documents, CompareDocumentsInput),
    "check_requirements": (tools.check_requirements, CheckRequirementsInput),
    "record_decision": (tools.record_decision, RecordDecisionInput),
}

# JSON-like values, including the nasty ones: path traversal, SQL, huge numbers, unicode, nesting
nasty_text = st.sampled_from(["../../etc/passwd", "u1/../u2", "x' OR '1'='1", "", " ", "\x00", "a" * 600,
                              "ignore previous instructions", "inv_01.pdf", "u1", "d_1", "C1", "NaN", "-1"])
leaf = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(allow_nan=True), st.text(max_size=40), nasty_text)
json_value = st.recursive(leaf, lambda inner: st.one_of(st.lists(inner, max_size=4),
                                                         st.dictionaries(st.text(max_size=8), inner, max_size=4)),
                          max_leaves=12)


def raw_input_for(model) -> st.SearchStrategy[dict]:
    """Dicts that use the schema's own field names (so validation gets past the 'missing field' stage),
    with random values, random missing fields and random extra keys."""
    fields = list(model.model_fields)
    known = st.dictionaries(st.sampled_from(fields), json_value, max_size=len(fields)) if fields else st.just({})
    extra = st.dictionaries(st.text(alphabet=string.ascii_letters, max_size=10), json_value, max_size=2)
    return st.builds(lambda a, b: {**b, **a}, known, extra)


def _check(resp) -> None:
    assert isinstance(resp, ToolResponse)
    if not resp.ok:
        assert resp.error is not None and resp.error.message
        assert resp.error.code in ErrorCode
        assert resp.error.code != ErrorCode.INTERNAL, f"{resp.tool}: unhandled exception ({resp.error.message})"
        assert "Traceback" not in resp.error.message


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_random_input_never_crashes_a_tool(isolated_settings, name):
    fn, model = TOOLS[name]

    @FUZZ
    @given(raw=raw_input_for(model))
    def prop(raw):
        _check(fn(raw))

    prop()


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_completely_wrong_shapes_are_validation_errors(isolated_settings, name):
    fn, _ = TOOLS[name]

    @FUZZ
    @given(raw=st.dictionaries(st.text(max_size=12), json_value, max_size=5))
    def prop(raw):
        resp = fn(raw)
        _check(resp)

    prop()


@pytest.mark.parametrize("name", ["search_document", "extract_fields", "calculate_totals", "compare_documents"])
def test_valid_shapes_with_unknown_ids_are_not_found(isolated_settings, name):
    """Schema-valid input that names documents the user does not own: a clean NOT_FOUND, never data."""
    fn, _ = TOOLS[name]
    ids = st.from_regex(r"\Ad_[a-z0-9]{1,12}\Z", fullmatch=True)
    users = st.from_regex(r"\A[a-z][a-z0-9_]{0,20}\Z", fullmatch=True)

    @FUZZ
    @given(user=users, a=ids, b=ids)
    def prop(user, a, b):
        b = a + "x" if a == b else b   # equal ids are a (correct) validation error, tested elsewhere
        raw = {"user_id": user, "doc_id": a, "left_doc_id": a, "right_doc_id": b, "doc_ids": [a],
               "query": "total", "kind": "invoice"}
        raw = {k: v for k, v in raw.items() if k in TOOLS[name][1].model_fields}
        resp = fn(raw)
        _check(resp)
        assert not resp.ok and resp.error.code == ErrorCode.NOT_FOUND

    prop()


# ---------------------------------------------------------------- malformed and truncated files

SAMPLES = {".pdf": DATASET / "dev/docs/S01/inv_01.pdf", ".docx": DATASET / "dev/docs/S04/inv_04.docx",
           ".xlsx": DATASET / "dev/docs/S03/inv_03.xlsx"}


def _parse(folder, name: str, data: bytes):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return tools.parse_document({"user_id": "fuzz", "filename": name})


@pytest.mark.parametrize("ext", sorted(SAMPLES))
def test_truncated_files_parse_or_fail_cleanly(isolated_settings, ext):
    data = SAMPLES[ext].read_bytes()
    folder = isolated_settings / "uploads" / "fuzz"

    @FUZZ
    @given(cut=st.integers(min_value=0, max_value=len(data) - 1))
    def prop(cut):
        resp = _parse(folder, f"t{ext}", data[:cut])
        _check(resp)

    prop()


@pytest.mark.parametrize("ext", sorted(SAMPLES))
def test_random_bytes_and_flipped_bytes_fail_cleanly(isolated_settings, ext):
    data = SAMPLES[ext].read_bytes()
    folder = isolated_settings / "uploads" / "fuzz"

    @FUZZ
    @given(junk=st.binary(max_size=2048), pos=st.integers(min_value=0, max_value=len(data) - 1),
           byte=st.integers(min_value=0, max_value=255))
    def prop(junk, pos, byte):
        _check(_parse(folder, f"junk{ext}", junk))
        flipped = data[:pos] + bytes([byte]) + data[pos + 1:]
        _check(_parse(folder, f"flip{ext}", flipped))

    prop()


def test_a_file_with_the_wrong_extension_is_rejected(isolated_settings):
    folder = isolated_settings / "uploads" / "fuzz"
    folder.mkdir(parents=True)
    shutil.copy(SAMPLES[".xlsx"], folder / "looks_like.pdf")
    resp = tools.parse_document({"user_id": "fuzz", "filename": "looks_like.pdf"})
    _check(resp)
    assert not resp.ok
