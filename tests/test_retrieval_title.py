"""ADR 0004: production BM25 indexes chunks with their document's title line (C6 winner: bm25_title).

The production search must rank exactly like the bm25_title retriever measured in evaluation/recall_at_k.py,
so the committed C6 numbers (results/recall_at_k.json, results/recall_at_k_ollama-nomic-embed-text.json) describe
what search_document now does. The returned chunk text and citation stay the chunk's own.
"""
import json

from evaluation import recall_at_k
from mcp_server.retrieval import search, title_line

ROOT = recall_at_k.ROOT


def test_title_line_skips_sheet_labels_and_blank_lines():
    assert title_line("\n[sheet: Summary]\nINVOICE INV-8792\nPO number: PO-3430") == "INVOICE INV-8792"
    assert title_line("") == ""


def test_production_search_ranks_like_the_measured_bm25_title_retriever(isolated_settings):
    db, chunks = recall_at_k.ingest("dev")
    ctx = recall_at_k.contextual_bm25(chunks)
    committed = {q["qid"]: q for q in json.loads((ROOT / "results" / "recall_at_k.json").read_text())["queries"]}
    for q in recall_at_k.load_queries():
        rel = recall_at_k.relevant(q, chunks)
        prod = [c.chunk_id for c in search(db, recall_at_k.USER, q["query"], top_k=len(chunks), title_context=True)]
        assert prod == ctx(q["query"]), q["qid"]
        assert recall_at_k.first_hit(prod, rel) == committed[q["qid"]]["bm25_title"], q["qid"]


def test_title_context_is_on_by_default_and_changes_only_the_index(isolated_settings):
    db, chunks = recall_at_k.ingest("dev")
    q = "Which country's legal system applies to agreement SA-325?"      # R21: the clause is on page 2
    on = search(db, recall_at_k.USER, q, top_k=3)
    off = search(db, recall_at_k.USER, q, top_k=3, title_context=False)
    assert any(c.filename == "contract_19.pdf" and c.page == 2 for c in on)
    assert not any(c.filename == "contract_19.pdf" and c.page == 2 for c in off)
    by_id = {c["chunk_id"]: c["text"] for c in chunks}
    assert all(c.text == by_id[c.chunk_id] for c in on)                  # no title text added to the result
