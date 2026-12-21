# ADR 0004: BM25 with the document title on every chunk, no vector index

Status: **accepted** (Dec 19 2026): approved by the team subject to the real-model regression check, which the
M3 run passed (see "Real-model regression check"). Implemented behind `RETRIEVAL_TITLE_CONTEXT` (on by default). Rubric C6 (L06: retrieval choice measured with recall@k). Evidence: `docs/experiments/c6_retrieval.md`.

## Context
`search_document` and `check_requirements` retrieve chunks with BM25 (`mcp_server/retrieval.py`). Chunks never
cross pages, so every chunk cites one page; the cost is that page 2 of a contract, or the `Lines` sheet of a
spreadsheet invoice, does not repeat the document's identifier ("SA-325", "INV-8792") the user asks about. The
plan listed BM25 plus optional embeddings, and the question was whether a vector index is worth adding.

## Options measured (30 labelled queries, 63 chunks of all 47 dev documents for one user)

| Retriever | recall@1 | recall@3 | recall@5 | MRR | literal r@3 | paraphrase r@3 |
| --- | --- | --- | --- | --- | --- | --- |
| BM25, plain (production until now) | 0.73 | 0.80 | 0.83 | 0.80 | 0.80 | 0.80 |
| Dense, `ollama/nomic-embed-text` (real neural embeddings) | 0.37 | 0.53 | 0.80 | 0.52 | 0.40 | 0.67 |
| Hybrid, RRF (k=60) of BM25 and dense | 0.53 | 0.77 | 0.80 | 0.68 | 0.73 | 0.80 |
| **BM25 + document title line on every chunk** | **0.87** | **1.00** | **1.00** | **0.93** | **1.00** | **1.00** |

Source: `results/recall_at_k_ollama-nomic-embed-text.json` (`python -m evaluation.recall_at_k --embed
ollama/nomic-embed-text`). Plain BM25 and BM25 + title are deterministic and give the same ranks in the offline
file `results/recall_at_k.json`.

Fresh-query check (264 template-generated queries with fields and wording the 30 do not use, written before the
comparison was run, `python -m scripts.retrieval_fresh_check`): recall@3 plain BM25 0.91, BM25 + title 1.00;
title ranks the right chunk higher on 38 queries and lower on 8 (all 8 still at rank 2); on recall@3 25 queries
move from miss to hit and none the other way (exact McNemar p ≈ 6e-8).

## Decision
Index every chunk with its document's title line prepended (a contextual chunk header). Only the indexed tokens
change: the returned text, page and citation are the chunk's own, so "no citation, no claim" and page-level
citations are unaffected. No vector index and no hybrid.

## Why
- Every plain-BM25 miss at k=3 on the 30 queries is a chunk that lacks the document identifier; the title line
  fixes all of them, on literal and paraphrased queries alike.
- Real embeddings lose to plain BM25 at k=1 and k=3. They help on paraphrases (r@3 0.67 vs 0.40 on literal) but
  not enough to beat BM25 there either (0.80), and hybrid fusion stays below BM25 at k=1 and k=3. The documents
  are identifier-heavy (invoice, PO and contract numbers), which is lexical matching's strength.
- Cost: no embedding model to pull and keep loaded next to the 3B model, no embedding calls at ingest (one per chunk on CPU), no vector store,
  no extra failure mode; the change is a few lines in one function and can be switched off.

## Consequences
- `RETRIEVAL_TITLE_CONTEXT=false` restores plain BM25; `evaluation/recall_at_k.py` keeps plain BM25 as its `bm25`
  baseline row, and `tests/test_retrieval_title.py` checks that production now ranks exactly like the measured
  `bm25_title` retriever.
- A chunk can now match on its title alone; with several documents uploaded, a query naming one document ranks all
  of that document's pages above other documents' pages. That is the intended behaviour.
- The fake-model dev eval is unchanged (32/40 with the flag on and off, no case changes): eval cases restrict
  search to the case's own documents, where the title matters less.

## Limits of the evidence
- BM25 + title was designed after looking at plain BM25's misses on the same 30 queries, so 1.00 there is
  optimistic; the fresh-query check reduces that bias but uses the same 47 synthetic documents and template.
- 30 queries: one query is 3.3 points of recall; 15 per style, one query is 6.7 points.
- One embedding model (nomic-embed-text, default settings, no fine-tuning); a larger model, chunking by clause or
  a re-ranker were not tried.
- All documents share one generator template and one title format; real supplier layouts without a clear title
  line would weaken the title header (the title is the first non-empty line of the first chunk).

## Real-model regression check (M3, done Dec 19)
All 40 dev cases, Qwen 2.5 3B, prompt v1, title context on, commit `2daba53`, Colab T4
(`results/dev_ollama-qwen2.5-3b_v1_title-on_2daba53_colab.json`), against Qwen at `2c6bccd` (title off, laptop
CPU). The cases that use retrieval (`search_document`, `check_requirements`): Q&A 8/8 (was 8/8), requirement
checks 7/8 (was 7/8; the failing case, DOC_023, fails in both runs and its evidence is the same with and without
the title line, `tests/test_rca_0007.py`). No retrieval-dependent case went from pass to fail. The one pass → fail
case, DOC_009, is a comparison that called only `extract_fields` and `compare_documents`, which read whole
documents and never the search, so retrieval is excluded by the code path and the title-off attribution run (O1)
is not needed (RCA 0008). The two runs also differ in hardware and in other code, so this is a no-regression
check, not a measurement of the retrieval change's effect on task success.

## Pending
1. Team approval: given Dec 19 2026, subject to the real-model regression check. **Done.**
2. Real-model regression check: all 40 dev cases on Qwen 2.5 3B (ADR 0005) with the change on, compared case by
   case with the Qwen run at `2c6bccd` (`docs/experiments/runbook_windows.md`, M3). Accept if no case goes from
   pass to fail and S3 / escalation accuracy are no worse; a pass → fail case is attributed with a title-off run
   on that case (O1) before anything is concluded.
3. If accepted, set Status to accepted and record the commit.
