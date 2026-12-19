"""recall@k for retrieval (C6, task B4): BM25 (production) vs dense vs hybrid on 30 labelled queries.

    python -m evaluation.recall_at_k                                   # BM25 + offline n-gram vectors (CI)
    python -m evaluation.recall_at_k --embed ollama/nomic-embed-text   # real embeddings from the compose ollama
    make recall [EMBED=ollama/nomic-embed-text]

Setup: every dev document (47 files, ~63 page chunks) is parsed for ONE user, and each query searches that
whole corpus, the way a user with a full inbox asks "when is INV-7511 due?". The documents share one template,
so the retriever has to find the right file and the right page among many look-alikes.

Labels (evaluation/dataset/retrieval/queries.jsonl) are written from the generator's ground truth, before any
retriever is run, and say WHERE the answer is: a file and a text snippet that the right chunk contains.
The relevant chunks are the chunks of that file that contain the snippet, so a label does not depend on chunk
ids or on any retriever. Half the queries reuse the document's words ("literal"), half paraphrase them
("paraphrase": "guarantee" for warranty, "arrive" for delivery date), which is where vectors should help.

Retrievers:
- bm25: mcp_server.retrieval.search with title_context=False: plain BM25, what search_document ran before
  ADR 0004 (the C6 baseline)
- dense: cosine over embeddings. "ngram" = hashed word + character 3-gram vectors (offline, deterministic,
  no model; a lexical stand-in, NOT a semantic model); "ollama/<model>" = real embeddings via LiteLLM
- hybrid: reciprocal rank fusion (RRF, k=60) of the bm25 and dense rankings
- bm25_title: BM25 over chunks prefixed with their document's title line (contextual chunk header), to test
  whether BM25's misses come from chunks that lack the document's identifier. Since ADR 0004 this is what
  search_document runs in production (tests/test_retrieval_title.py checks the two rank the same)

Output: results/recall_at_k.json (per retriever recall@1/3/5 and MRR, by query style, and per query ranks).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evaluation" / "dataset"
QUERIES = DATASET / "retrieval" / "queries.jsonl"
RESULTS = ROOT / "results"
KS = (1, 3, 5)
RRF_K = 60
USER = "recall_eval"


# ---------------------------------------------------------------- labelled queries

def _d(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%B %Y}"


def _m(v: str) -> str:
    return f"{Decimal(v):,.2f}"


def build_queries(split: str = "dev") -> list[dict]:
    """30 queries from the generator's ground truth. Fixed list: written before any retriever ran."""
    from evaluation.generate import load_truth

    t = lambda s: load_truth(split, s)  # noqa: E731
    doc = lambda s, f: t(s)["documents"][f]["fields"]  # noqa: E731
    q: list[dict] = []

    def add(query: str, file: str, snippet: str, style: str, kind: str) -> None:
        q.append({"qid": f"R{len(q) + 1:02d}", "query": query, "file": file, "snippet": snippet,
                  "style": style, "kind": kind})

    # invoices: due date and total (header on page 1)
    for s, f, style in (("S01", "inv_01.pdf", "literal"), ("S02", "inv_02.pdf", "paraphrase"),
                        ("S07", "inv_07.docx", "literal"), ("S12", "inv_12.pdf", "paraphrase"),
                        ("S17", "inv_17.docx", "literal"), ("S29", "inv_29.docx", "paraphrase")):
        x = doc(s, f)
        text = (f"payment due date of invoice {x['invoice_number']}" if style == "literal"
                else f"By when do we have to pay {x['invoice_number']}?")
        add(text, f, f"Payment due date: {_d(x['due_date'])}", style, "invoice_due")
    for s, f, style in (("S04", "inv_04.docx", "literal"), ("S08", "inv_08.pdf", "paraphrase"),
                        ("S14", "inv_14.pdf", "literal"), ("S26", "inv_26.pdf", "paraphrase")):
        x = doc(s, f)
        text = (f"total amount of invoice {x['invoice_number']}" if style == "literal"
                else f"How much does {x['invoice_number']} charge us altogether?")
        add(text, f, f"Total: {_m(x['total'])}", style, "invoice_total")
    # purchase orders and receipts: dates
    for s, f, style in (("S05", "po_05.pdf", "literal"), ("S11", "po_11.pdf", "paraphrase"),
                        ("S18", "po_18.docx", "literal"), ("S27", "po_27.xlsx", "paraphrase")):
        x = doc(s, f)
        text = (f"delivery date on purchase order {x['po_number']}" if style == "literal"
                else f"When should the goods we ordered on {x['po_number']} arrive?")
        add(text, f, f"Delivery date: {_d(x['delivery_date'])}", style, "po_delivery")
    for s, f, style in (("S09", "grn_09.pdf", "literal"), ("S28", "grn_28.pdf", "paraphrase")):
        x = doc(s, f)
        text = (f"received date of delivery receipt {x['receipt_number']}" if style == "literal"
                else f"On what day did the shipment {x['receipt_number']} reach us?")
        add(text, f, f"Received date: {_d(x['received_date'])}", style, "receipt_date")
    # spreadsheet line items: the Lines sheet is page 2 and does not repeat the invoice number
    for s, f, style in (("S03", "inv_03.xlsx", "literal"), ("S06", "inv_06.xlsx", "paraphrase"),
                        ("S15", "inv_15.xlsx", "literal")):
        x = doc(s, f)
        ln = x["lines"][-1] if s != "S15" else next(v for v in x["lines"] if v["description"] == "Loyalty discount")
        text = (f"unit price of {ln['description']} on invoice {x['invoice_number']}" if style == "literal"
                else f"What did {x['supplier']} bill per unit for the {ln['description'].split()[0].lower()} "
                     f"on {x['invoice_number']}?")
        add(text, f, ln["description"], style, "xlsx_line")
    # contracts: clauses, some on page 2 (which does not repeat the contract number)
    contract_q = [
        ("S19", "contract_19.pdf", "warranty", "literal", "warranty period in contract {n}",),
        ("S19", "contract_19.pdf", "law", "paraphrase", "Which country's legal system applies to agreement {n}?"),
        ("S20", "contract_20.docx", "termination", "literal", "termination notice in contract {n}"),
        ("S21", "contract_21.pdf", "interest", "paraphrase", "What penalty applies if {s} is paid late under {n}?"),
        ("S22", "contract_22.docx", "insurance", "literal", "insurance of goods during transport, contract {n}"),
        ("S30", "contract_30.docx", "warranty", "paraphrase", "How long does {s} guarantee the equipment against faults?"),
        ("S31", "contract_31.pdf", "iso", "literal", "ISO 9001 certificate requirement in contract {n}"),
        ("S31", "contract_31.pdf", "confidentiality", "paraphrase", "Must the parties keep the deal {n} secret?"),
        ("S32", "contract_32.pdf", "termination", "paraphrase", "How much warning is needed to end agreement {n}?"),
        ("S23", "contract_23.pdf", "payment", "literal", "payment terms days in contract {n}"),
        ("S32", "contract_32.pdf", "delivery", "paraphrase", "How quickly must {s} ship the goods after an order?"),
    ]
    for s, f, clause, style, tmpl in contract_q:
        x = doc(s, f)
        add(tmpl.format(n=x["contract_number"], s=x["supplier"]), f, x["clauses"][clause].split(":")[0] + ":",
            style, "contract_clause")
    assert len(q) == 30, len(q)
    return q


def write_queries(path: Path = QUERIES) -> list[dict]:
    qs = build_queries()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in qs))
    return qs


def load_queries(path: Path = QUERIES) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


# ---------------------------------------------------------------- corpus

def ingest(split: str = "dev") -> tuple[Path, list[dict]]:
    """Parse every document of the split for one user in a fresh data folder. Returns (db path, chunks)."""
    tmp = Path(tempfile.mkdtemp(prefix="aidoc_recall_"))
    os.environ["DATA_DIR"] = str(tmp)
    from common.config import get_settings

    get_settings.cache_clear()
    from common.db import connect
    from mcp_server import tools

    s = get_settings()
    up = s.upload_dir / USER
    up.mkdir(parents=True)
    for p in sorted((DATASET / split / "docs").rglob("*")):
        if p.suffix.lower() in (".pdf", ".docx", ".xlsx"):
            shutil.copy(p, up / p.name)
            tools.parse_document({"user_id": USER, "filename": p.name})   # the empty PDF fails cleanly: skipped
    with connect(s.db_path) as conn:
        rows = conn.execute("SELECT c.chunk_id, d.filename, c.page, c.text FROM chunks c JOIN documents d "
                            "ON d.doc_id = c.doc_id WHERE c.user_id = ? ORDER BY d.filename, c.page, c.rowid", (USER,)).fetchall()
    return s.db_path, [dict(r) for r in rows]


def relevant(q: dict, chunks: list[dict]) -> set[str]:
    norm = lambda x: " ".join(x.lower().split())  # noqa: E731
    return {c["chunk_id"] for c in chunks if c["filename"] == q["file"] and norm(q["snippet"]) in norm(c["text"])}


# ---------------------------------------------------------------- retrievers

def bm25_ranking(db_path: Path, query: str, n: int) -> list[str]:
    from mcp_server.retrieval import search

    return [c.chunk_id for c in search(db_path, USER, query, top_k=n, title_context=False)]   # plain BM25 baseline


def contextual_bm25(chunks: list[dict]):
    """Experiment: BM25 over chunks prefixed with their document's title line ("INVOICE INV-8792",
    "SUPPLY AGREEMENT SA-325"), so a page-2 chunk still carries the identifier the user asks about.
    Same tokenizer, BM25Plus and must-share-a-term filter as production; only the indexed text differs."""
    from rank_bm25 import BM25Plus

    from mcp_server.retrieval import tokenize

    title: dict[str, str] = {}
    for c in chunks:   # chunks are in file/page order, so the first chunk of a file holds its title
        lines = [ln for ln in c["text"].splitlines() if ln.strip() and not ln.startswith("[sheet:")]
        title.setdefault(c["filename"], lines[0] if lines else "")
    corpus = [tokenize(title[c["filename"]] + "\n" + c["text"]) for c in chunks]
    bm = BM25Plus(corpus)

    def ranking(query: str) -> list[str]:
        q = tokenize(query)
        scores = bm.get_scores(q)
        keep = [i for i, toks in enumerate(corpus) if set(q) & set(toks)]
        return [chunks[i]["chunk_id"] for i in sorted(keep, key=lambda i: (-scores[i], i))]

    return ranking


_W = re.compile(r"[a-z0-9]+")
DIM = 1 << 16


def ngram_vector(text: str) -> dict[int, float]:
    """Hashed word unigrams + character 3-grams, log-scaled, L2-normalised (sparse dict)."""
    low = text.lower()
    feats: dict[int, float] = {}
    toks = _W.findall(low)
    grams = [f"w:{t}" for t in toks] + [f"c:{w[i:i + 3]}" for w in toks for i in range(max(1, len(w) - 2))]
    for g in grams:
        h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=4).digest(), "little") % DIM
        feats[h] = feats.get(h, 0.0) + 1.0
    feats = {k: 1.0 + math.log(v) for k, v in feats.items()}
    norm = math.sqrt(sum(v * v for v in feats.values())) or 1.0
    return {k: v / norm for k, v in feats.items()}


def _cos_sparse(a: dict[int, float], b: dict[int, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


class Dense:
    def __init__(self, embed: str, chunks: list[dict]):
        self.embed, self.chunks = embed, chunks
        texts = [c["text"] for c in chunks]
        self.vecs = self._embed(texts, "search_document: ")

    def _embed(self, texts: list[str], prefix: str) -> list:
        if self.embed == "ngram":
            return [ngram_vector(t) for t in texts]
        import litellm

        base = os.getenv("LLM_API_BASE") or "http://localhost:11434"
        out = []
        for i in range(0, len(texts), 16):
            r = litellm.embedding(model=self.embed, input=[prefix + t for t in texts[i:i + 16]], api_base=base)
            out += [d["embedding"] for d in r.data]
        return [self._unit(v) for v in out]

    @staticmethod
    def _unit(v: list[float]) -> list[float]:
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def ranking(self, query: str) -> list[str]:
        qv = self._embed([query], "search_query: ")[0]
        if self.embed == "ngram":
            scores = [_cos_sparse(qv, v) for v in self.vecs]
        else:
            scores = [sum(a * b for a, b in zip(qv, v)) for v in self.vecs]
        order = sorted(range(len(self.chunks)), key=lambda i: (-scores[i], i))   # ties: stable corpus order
        return [self.chunks[i]["chunk_id"] for i in order]


def rrf(*rankings: list[str], k: int = RRF_K, order: dict[str, int] | None = None) -> list[str]:
    """Reciprocal rank fusion. Ties go to the stable corpus order (doc ids are random per run)."""
    score: dict[str, float] = {}
    for r in rankings:
        for pos, cid in enumerate(r):
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + pos + 1)
    return sorted(score, key=lambda c: (-score[c], (order or {}).get(c, 0), c))


# ---------------------------------------------------------------- metrics

def first_hit(ranking: list[str], rel: set[str]) -> int | None:
    return next((i + 1 for i, c in enumerate(ranking) if c in rel), None)


def summarize(ranks: list[int | None]) -> dict:
    n = len(ranks)
    out = {f"recall@{k}": round(sum(1 for r in ranks if r is not None and r <= k) / n, 4) for k in KS}
    out["mrr"] = round(sum(1.0 / r for r in ranks if r) / n, 4)
    out["n"] = n
    return out


def run(embed: str = "ngram", split: str = "dev", queries: list[dict] | None = None) -> dict:
    queries = queries or load_queries()
    db, chunks = ingest(split)
    dense = Dense(embed, chunks)
    pos = {c["chunk_id"]: i for i, c in enumerate(chunks)}
    ctx = contextual_bm25(chunks)
    per_query, ranks = [], {"bm25": [], "dense": [], "hybrid": [], "bm25_title": []}
    for q in queries:
        rel = relevant(q, chunks)
        if not rel:
            raise SystemExit(f"{q['qid']}: label matches no chunk ({q['file']}: {q['snippet']!r})")
        b = bm25_ranking(db, q["query"], len(chunks))
        d = dense.ranking(q["query"])
        h = rrf(b, d, order=pos)
        row = {"qid": q["qid"], "style": q["style"], "kind": q["kind"], "query": q["query"], "file": q["file"],
               "relevant": sorted(f"{c['filename']} p.{c['page']}" for c in chunks if c["chunk_id"] in rel)}
        for name, r in (("bm25", b), ("dense", d), ("hybrid", h), ("bm25_title", ctx(q["query"]))):
            row[name] = first_hit(r, rel)
            ranks[name].append(row[name])
        per_query.append(row)
    shutil.rmtree(db.parent, ignore_errors=True)
    styles = sorted({q["style"] for q in queries})
    table = {name: {**summarize(rs), "by_style": {s: summarize([r for r, q in zip(rs, queries) if q["style"] == s])
                                                  for s in styles}}
             for name, rs in ranks.items()}
    return {"embed": embed, "dense_kind": "lexical n-gram hashing (offline stand-in)" if embed == "ngram" else "neural embeddings",
            "split": split, "n_queries": len(queries), "n_chunks": len(chunks), "rrf_k": RRF_K,
            "retrievers": table, "queries": per_query}


def markdown(result: dict) -> str:
    lines = [f"recall@k on {result['n_queries']} queries over {result['n_chunks']} chunks "
             f"(dense = {result['embed']}, {result['dense_kind']})", "",
             "| retriever | recall@1 | recall@3 | recall@5 | MRR | literal r@3 | paraphrase r@3 |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, m in result["retrievers"].items():
        bs = m["by_style"]
        lines.append(f"| {name} | {m['recall@1']:.2f} | {m['recall@3']:.2f} | {m['recall@5']:.2f} | {m['mrr']:.2f} | "
                     f"{bs.get('literal', {}).get('recall@3', 0):.2f} | {bs.get('paraphrase', {}).get('recall@3', 0):.2f} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="recall@k: BM25 vs dense vs hybrid")
    p.add_argument("--embed", default="ngram", help="ngram (offline) or a LiteLLM embedding model, e.g. ollama/nomic-embed-text")
    p.add_argument("--write-queries", action="store_true", help="rebuild queries.jsonl from the ground truth")
    p.add_argument("--out", type=Path, default=None, help="default: results/recall_at_k.json (ngram) or recall_at_k_<model>.json")
    p.add_argument("--overwrite", action="store_true", help="allow replacing an existing results file")
    a = p.parse_args(argv)
    if a.write_queries or not QUERIES.exists():
        write_queries()
    slug = "" if a.embed == "ngram" else "_" + re.sub(r"[^a-z0-9]+", "-", a.embed.lower()).strip("-")
    out = a.out or RESULTS / f"recall_at_k{slug}.json"
    from evaluation.run_eval import refuse_overwrite

    refuse_overwrite(out, a.overwrite, "Pass --out results/<new name>.json, or --overwrite on purpose.")
    result = run(a.embed)
    out.parent.mkdir(parents=True, exist_ok=True)
    result["command"] = "python -m evaluation.recall_at_k " + " ".join(argv if argv is not None else sys.argv[1:])
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(markdown(result))
    print(f"\nresults -> {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
