# C6 retrieval: recall@k with real embeddings, decision and validation (Dec 19 2026)

**Result:** BM25 with the document title line on every chunk is the best retriever on all four measures, ahead
of plain BM25, real neural embeddings (`nomic-embed-text`) and their hybrid. The application did **not** use it
yet; the change is now implemented on PR #23's branch behind a flag and validated offline (ADR 0004). Nothing is
merged.

## 1. Verification of the reported results

File: `results/recall_at_k_ollama-nomic-embed-text.json`, committed byte-for-byte as uploaded (sha256
`4eca1133065a62529b77d68db7f0197e09861b6c4354dd0ce5f445cb4caaf594`). Command stored in it:
`python -m evaluation.recall_at_k --embed ollama/nomic-embed-text`. Configuration: split dev, 30 queries, 63
chunks, `dense_kind = "neural embeddings"`, RRF k = 60.

| Check | Result |
| --- | --- |
| Reported table vs the file's summary | all 24 numbers match (rounded to 2 decimals) |
| Summary vs a recomputation from the 30 per-query ranks | recall@1/3/5 and MRR match exactly for all four retrievers |
| BM25 and BM25 + title ranks vs the committed offline run (`results/recall_at_k.json`) | identical for all 30 queries: both are deterministic, so only the dense and hybrid rows changed |
| BM25 + title misses at rank 1 | 4 paraphrased queries: R06 (rank 2), R18 (rank 2), R21 (rank 3), R28 (rank 2); every query is found by rank 3 |
| Not recorded in the file | git commit, seed and wall time (`recall_at_k.py` does not write them; the BM25 identity with the offline run shows it used the same retrieval code) |

## 2. Results

| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR | Literal R@3 | Paraphrase R@3 |
|---|---:|---:|---:|---:|---:|---:|
| BM25 (plain) | 0.73 | 0.80 | 0.83 | 0.80 | 0.80 | 0.80 |
| Dense (`nomic-embed-text`) | 0.37 | 0.53 | 0.80 | 0.52 | 0.40 | 0.67 |
| Hybrid (RRF) | 0.53 | 0.77 | 0.80 | 0.68 | 0.73 | 0.80 |
| **BM25 + title** | **0.87** | **1.00** | **1.00** | **0.93** | **1.00** | **1.00** |

![recall@k by retriever](figures/c6_recall_by_retriever.svg)

![recall@3 by query style](figures/c6_recall3_by_style.svg)

Real embeddings against the offline n-gram stand-in (`results/recall_at_k.json`): dense recall@3 rose from 0.37
to 0.53 and hybrid from 0.63 to 0.77, so the neural model is a real improvement over the lexical stand-in, but
not over BM25.

Where each retriever wins and loses (per-query ranks in the file):

- Plain BM25 misses at k=3 on 6 queries: R17, R18, R19 (spreadsheet `Lines` sheet, page 2), R20, R21, R28 (contract
  clauses on page 2). None of those chunks contains the identifier in the query.
- Dense is better than BM25 on paraphrases (R12, R28 at rank 1-2 where BM25 is at 2 and 9) and worse on literal
  identifier queries (R03 rank 9, R19 rank 20), plausibly because near-identical identifiers
  ("INV-5963", "INV-5982") embed close together.
- Hybrid inherits both: it fixes some paraphrases but lets dense pull literal hits down.
- BM25 + title fixes all 6 BM25 misses and loses no BM25 hit at k=3.

## 3. Why BM25 + title (experimental justification)

1. **Best on every measure** on the 30 queries, on literal and paraphrased queries alike.
2. **The failure mechanism is known and targeted.** Page-level chunking (so every citation is one page) leaves
   page-2 chunks without the document's identifier; prepending the title line puts it back. It does not change
   the chunk text, the page or the citation.
3. **It generalises beyond the 30 queries it was designed on** (section 5): 264 fresh queries, recall@3 0.91 →
   1.00, 25 misses become hits and none the other way.
4. **Cheaper and simpler than the alternatives.** No embedding model next to the 3B model on a CPU laptop, no
   embedding call per chunk at upload, no vector store; a flag switches it off.
5. **Embeddings did not earn their cost here.** Even on paraphrases, dense (0.67) and hybrid (0.80) do not beat
   plain BM25 (0.80) at k=3.

## 4. Does the application use it?

**It did not.** `mcp_server/retrieval.search`, used by `search_document` and `check_requirements`, ran plain BM25.

**Change (PR #23 branch, ADR 0004):**
- `mcp_server/retrieval.py`: each chunk is tokenised with its document's title line (first non-empty line of the
  document's first chunk, sheet labels skipped) prepended; rows are read in file/page order so the title is
  found the same way as in the experiment. Returned chunks are unchanged.
- `common/config.py`: `retrieval_title_context: bool = True` (`RETRIEVAL_TITLE_CONTEXT=false` restores plain BM25).
- `evaluation/recall_at_k.py`: its `bm25` row stays plain BM25 (`title_context=False`), so the committed C6 files
  still regenerate and the baseline is still measured.

**Validation done here (offline, no model):**

| Check | Result |
| --- | --- |
| Production search ranks exactly like the measured `bm25_title` retriever, every one of the 30 queries | pass (`tests/test_retrieval_title.py`) |
| Committed C6 numbers still regenerate (`tests/test_eval_phase2.py`) | pass |
| Fresh-query check, 264 queries (`results/retrieval_fresh_check.json`) | recall@3 0.91 → 1.00, see section 5 |
| Fake-model dev eval, flag on vs off | 32/40 both, no case changes (eval cases search only their own documents) |
| Full test suite, CI gate | see the PR |

**Still to validate before the final freeze (needs Ollama):** approved by the team on Dec 19 subject to this
check. All 40 dev cases on Qwen 2.5 3B with the flag on, compared case by case with the Qwen run at `2c6bccd`
(`docs/experiments/runbook_windows.md`, M3; title-off attribution only for cases that regress, O1). This is the end-to-end check that better retrieval does not change answers for the worse.

## 5. Fresh-query check

`python -m scripts.retrieval_fresh_check` builds queries from the dev ground truth with fields and templates the
30 do not use (supplier, buyer, VAT, line quantities, every contract clause; one literal and one question per
item), fixed in the script before it was run. 264 queries, 0 skipped.

| Retriever | recall@1 | recall@3 | recall@5 | MRR | literal r@3 | question r@3 |
| --- | --- | --- | --- | --- | --- | --- |
| BM25 (plain) | 0.86 | 0.91 | 0.94 | 0.89 | 0.90 | 0.91 |
| BM25 + title | 0.97 | 1.00 | 1.00 | 0.98 | 1.00 | 1.00 |
| Dense (offline n-gram stand-in) | 0.36 | 0.58 | 0.85 | 0.53 | 0.52 | 0.64 |
| Hybrid (n-gram) | 0.50 | 0.83 | 0.95 | 0.69 | 0.73 | 0.92 |

![fresh check by kind](figures/c6_fresh_check_by_kind.svg)

Gains are where the identifier is missing from the chunk: contract clauses (0.82 → 1.00) and line items on
purchase orders (0.73 → 1.00) and invoices (0.93 → 1.00). Header fields were already at 1.00. Title ranks the right
chunk lower on 8 queries (supplier, VAT, buyer and two clauses), each from rank 1 to rank 2. On hit@3, 25 queries
go from miss to hit and 0 the other way: exact McNemar p = 2 × 0.5^25 ≈ 6e-8. The dense rows here use the offline
n-gram stand-in, not real embeddings (no Ollama in this environment).

## 6. Limitations of the 30-query evaluation

- **Small sample.** One query is 3.3 points of recall (6.7 points within a style). A 95% Wilson interval around
  recall@3 = 0.80 (24/30) is roughly 0.63–0.90, so plain BM25 and hybrid (0.77) are not distinguishable; BM25 + title
  at 30/30 is (interval about 0.89–1.00).
- **Designed on the test queries.** BM25 + title was proposed after reading plain BM25's misses on these same
  30 queries; its 1.00 there is optimistic. The fresh-query check reduces this bias but does not remove it.
- **Synthetic, uniform documents.** 47 dev documents from one generator, one layout and one title format per
  document kind, 63 chunks. Real supplier documents without a clear first-line title, or with many pages, were not
  tested.
- **Template queries.** Literal and paraphrased queries were written from templates by the team, not taken from
  real users; paraphrase quality is limited to a few rewrites per kind.
- **One corpus per user.** Every query searches all 47 documents; in the eval cases and in typical use a search is
  restricted to the documents of one task, which is easier.
- **One embedding model, default settings.** `nomic-embed-text` with its search prefixes, no fine-tuning, no
  re-ranker, no clause-level chunking; a stronger model could change the dense rows.
- **Recall of the right chunk, not answer quality.** Whether the agent then answers correctly is measured by the
  eval cases, not here.
- **Missing metadata.** The results file does not store the commit or wall time.

## 7. Regenerate

```bash
python -m evaluation.recall_at_k                                   # offline (CI), results/recall_at_k.json (refuses to overwrite)
python -m evaluation.recall_at_k --embed ollama/nomic-embed-text   # real embeddings, needs Ollama
python -m scripts.retrieval_fresh_check                            # results/retrieval_fresh_check.json (refuses to overwrite; --print to only print)
python -m scripts.retrieval_charts                                 # docs/experiments/figures/c6_*.svg
pytest -q tests/test_retrieval_title.py tests/test_eval_phase2.py
```
