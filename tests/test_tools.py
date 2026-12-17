import json

from common.schemas import ErrorCode
from mcp_server import tools
from tests.conftest import make_invoice_pdf


def _upload(tmp, user="u1", name="inv.pdf", **kw):
    return make_invoice_pdf(tmp / "uploads" / user / name, **kw)


def test_parse_and_search_with_page_citation(isolated_settings):
    _upload(isolated_settings)
    r = tools.parse_document({"user_id": "u1", "filename": "inv.pdf"})
    assert r.ok and r.data["pages"] == 2
    s = tools.search_document({"user_id": "u1", "query": "late payment interest"})
    assert s.ok and s.data["chunks"][0]["page"] == 2


def test_parse_is_idempotent(isolated_settings):
    _upload(isolated_settings)
    a = tools.parse_document({"user_id": "u1", "filename": "inv.pdf"})
    b = tools.parse_document({"user_id": "u1", "filename": "inv.pdf"})
    assert a.data["doc_id"] == b.data["doc_id"]


def test_validation_error_is_structured(isolated_settings):
    r = tools.parse_document({"user_id": "u1", "filename": "../../etc/passwd"})
    assert not r.ok and r.error.code == ErrorCode.VALIDATION and not r.error.retryable


def test_missing_file_not_found(isolated_settings):
    r = tools.parse_document({"user_id": "u1", "filename": "nope.pdf"})
    assert r.error.code == ErrorCode.NOT_FOUND


def test_fake_pdf_rejected_by_magic_bytes(isolated_settings):
    p = isolated_settings / "uploads" / "u1" / "evil.pdf"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"MZ\x90\x00 not a pdf")
    r = tools.parse_document({"user_id": "u1", "filename": "evil.pdf"})
    assert r.error.code == ErrorCode.PARSE_FAILED


def test_user_isolation(isolated_settings):
    _upload(isolated_settings, user="alice")
    doc = tools.parse_document({"user_id": "alice", "filename": "inv.pdf"}).data["doc_id"]
    # Bob sees nothing by search, and cannot target Alice's doc_id directly.
    assert tools.search_document({"user_id": "bob", "query": "invoice"}).data["chunks"] == []
    r = tools.search_document({"user_id": "bob", "query": "invoice", "doc_ids": [doc]})
    assert r.error.code == ErrorCode.NOT_FOUND


def test_injected_fault_is_retryable(isolated_settings):
    (isolated_settings / "faults.json").write_text(json.dumps({"search_document": "error"}))
    r = tools.search_document({"user_id": "u1", "query": "x"})
    assert r.error.code == ErrorCode.INTERNAL and r.error.retryable
