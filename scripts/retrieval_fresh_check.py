"""Fresh-query check of the C6 retrieval decision (ADR 0004): plain BM25 vs BM25 + title on queries outside the 30.

    python -m scripts.retrieval_fresh_check            # offline, deterministic, ~1 min; writes results/retrieval_fresh_check.json
    python -m scripts.retrieval_fresh_check --print    # print only, write nothing

Why: bm25_title was designed after looking at plain BM25's misses on the same 30 queries it was scored on, so
its 1.00 recall@3 there is optimistic. This script builds a second query set mechanically from the dev ground
truth, with templates and fields **not used by the 30 queries** (supplier, buyer, VAT, line quantities, every
contract clause), fixed in this file before the comparison was run, and scores plain BM25, BM25 + title (what
search_document runs since ADR 0004) and the offline n-gram dense/hybrid retrievers on them.

Limits, stated in the output: the queries are template-generated over the same 47 dev documents and the same
document template; they test generalisation to new questions, not to new documents or to real user wording.
No dataset file is written or changed (the queries are generated at run time); held-out is not touched.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from decimal import Decimal
from pathlib import Path

from evaluation import recall_at_k as R

OUT = R.RESULTS / "retrieval_fresh_check.json"


def _m(v: str) -> str:
    return f"{Decimal(v):,.2f}"


def build_queries(split: str = "dev") -> list[dict]:
    """Two styles per item: 'literal' (field words + identifier) and 'question' (a natural question)."""
    q: list[dict] = []

    def add(literal: str, question: str, file: str, snippet: str, kind: str) -> None:
        for style, text in (("literal", literal), ("question", question)):
            q.append({"qid": f"F{len(q) + 1:03d}", "query": text, "file": file, "snippet": snippet,
                      "style": style, "kind": kind})

    for path in sorted(glob.glob(str(R.DATASET / split / "docs" / "S*" / "expected.json"))):
        for fn, d in json.loads(Path(path).read_text())["documents"].items():
            x, kind = d.get("fields") or {}, d["kind"]
            if kind == "invoice":
                n = x["invoice_number"]
                add(f"supplier of invoice {n}", f"Which company issued invoice {n}?", fn, f"Supplier: {x['supplier']}",
                    "invoice_supplier")
                if x.get("tax"):
                    add(f"VAT amount on invoice {n}", f"How much tax was charged on {n}?", fn, f"VAT: {_m(x['tax'])}",
                        "invoice_vat")
                if x.get("lines"):
                    desc = x["lines"][-1]["description"]
                    add(f"quantity of {desc} on invoice {n}", f"How many {desc.lower()} were billed on {n}?", fn,
                        f"Description: {desc}", "invoice_line")
            elif kind == "purchase_order":
                n = x["po_number"]
                add(f"buyer on purchase order {n}", f"Who placed order {n}?", fn, f"Buyer: {x['buyer']}", "po_buyer")
                if x.get("lines"):
                    desc = x["lines"][-1]["description"]
                    add(f"quantity of {desc} on purchase order {n}", f"How many {desc.lower()} did we order on {n}?", fn,
                        f"Description: {desc}", "po_line")
            elif kind == "delivery_receipt":
                n = x["receipt_number"]
                add(f"supplier on delivery receipt {n}", f"Who delivered shipment {n}?", fn, f"Supplier: {x['supplier']}",
                    "receipt_supplier")
            elif kind == "contract":
                n = x["contract_number"]
                for clause in (x.get("clauses") or {}).values():
                    label = clause.split(":")[0]
                    add(f"{label.lower()} in contract {n}", f"What does agreement {n} say about {label.lower()}?", fn,
                        label + ":", "contract_clause")
    return q


def run(split: str = "dev") -> dict:
    from mcp_server.retrieval import search

    queries = build_queries(split)
    db, chunks = R.ingest(split)
    dense = R.Dense("ngram", chunks)
    pos = {c["chunk_id"]: i for i, c in enumerate(chunks)}
    kept, skipped, ranks, rows = [], [], {"bm25": [], "bm25_title": [], "dense_ngram": [], "hybrid_ngram": []}, []
    for q in queries:
        rel = R.relevant(q, chunks)
        if not rel:
            skipped.append(q["qid"])
            continue
        b = [c.chunk_id for c in search(db, R.USER, q["query"], top_k=len(chunks), title_context=False)]
        t = [c.chunk_id for c in search(db, R.USER, q["query"], top_k=len(chunks), title_context=True)]
        d = dense.ranking(q["query"])
        row = {"qid": q["qid"], "style": q["style"], "kind": q["kind"], "query": q["query"], "file": q["file"]}
        for name, r in (("bm25", b), ("bm25_title", t), ("dense_ngram", d), ("hybrid_ngram", R.rrf(b, d, order=pos))):
            row[name] = R.first_hit(r, rel)
            ranks[name].append(row[name])
        kept.append(q)
        rows.append(row)
    groups = {"style": sorted({q["style"] for q in kept}), "kind": sorted({q["kind"] for q in kept})}
    table = {name: {**R.summarize(rs),
                    **{f"by_{g}": {v: R.summarize([r for r, q in zip(rs, kept) if q[g] == v]) for v in vals}
                       for g, vals in groups.items()}}
             for name, rs in ranks.items()}
    better = sum(1 for r in rows if (r["bm25_title"] or 10**6) < (r["bm25"] or 10**6))
    worse = sum(1 for r in rows if (r["bm25_title"] or 10**6) > (r["bm25"] or 10**6))
    return {"kind": "retrieval_fresh_check", "split": split, "n_queries": len(kept), "n_skipped_unlabelled": len(skipped),
            "skipped": skipped, "n_chunks": len(chunks),
            "title_vs_plain": {"title_ranks_higher": better, "title_ranks_lower": worse,
                               "same": len(rows) - better - worse},
            "retrievers": table, "queries": rows,
            "limits": "template-generated questions over the same 47 dev documents; not new documents, not real user wording",
            "command": "python -m scripts.retrieval_fresh_check"}


def markdown(r: dict) -> str:
    out = [f"Fresh-query check: {r['n_queries']} queries over {r['n_chunks']} chunks "
           f"({r['n_skipped_unlabelled']} generated queries skipped: label in no chunk).", "",
           "| retriever | recall@1 | recall@3 | recall@5 | MRR | literal r@3 | question r@3 |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, m in r["retrievers"].items():
        st = m["by_style"]
        out.append(f"| {name} | {m['recall@1']:.2f} | {m['recall@3']:.2f} | {m['recall@5']:.2f} | {m['mrr']:.2f} | "
                   f"{st['literal']['recall@3']:.2f} | {st['question']['recall@3']:.2f} |")
    kinds = sorted(r["retrievers"]["bm25"]["by_kind"])
    out += ["", "| kind | n | bm25 r@3 | bm25_title r@3 |", "| --- | --- | --- | --- |"]
    for k in kinds:
        a, b = r["retrievers"]["bm25"]["by_kind"][k], r["retrievers"]["bm25_title"]["by_kind"][k]
        out.append(f"| {k} | {a['n']} | {a['recall@3']:.2f} | {b['recall@3']:.2f} |")
    tv = r["title_vs_plain"]
    out += ["", f"BM25 + title ranks the right chunk higher on {tv['title_ranks_higher']} queries, lower on "
            f"{tv['title_ranks_lower']}, the same on {tv['same']}."]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--print", action="store_true", help="print the table only, write no file")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    if not a.print and a.out.exists():
        print(f"{a.out} exists; results are append-only. Use --out with a new name or --print.", file=sys.stderr)
        return 1
    r = run()
    sys.stdout.write(markdown(r))
    if not a.print:
        a.out.write_text(json.dumps(r, indent=2) + "\n")
        print(f"results -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
