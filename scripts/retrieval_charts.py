"""C6 retrieval charts as static SVG, from the committed results files (no plotting library needed).

    python -m scripts.retrieval_charts      # writes docs/experiments/figures/c6_*.svg

Charts:
- c6_recall_by_retriever.svg: recall@1/3/5 per retriever, real embeddings run (recall_at_k_ollama-nomic-embed-text.json)
- c6_recall3_by_style.svg: recall@3 on literal vs paraphrase queries, same run
- c6_fresh_check_by_kind.svg: recall@3 of plain BM25 vs BM25 + title per query kind (retrieval_fresh_check.json)

Deterministic output, so the figures can be checked against the files. Colors: validated categorical slots 1-3.
"""
from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
OUT = ROOT / "docs" / "experiments" / "figures"
SERIES = ("#257de0", "#f47230", "#00b894")       # categorical slots 1-3 (validated all-pairs, light surface)
TEXT, MUTED, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
NAMES = {"bm25": "BM25 (plain)", "dense": "Dense (nomic-embed-text)", "hybrid": "Hybrid (RRF)",
         "bm25_title": "BM25 + title", "dense_ngram": "Dense (n-gram)", "hybrid_ngram": "Hybrid (n-gram)"}


def grouped_bars(title: str, subtitle: str, groups: list[str], series: list[tuple[str, list[float]]],
                 note: str, vmax: float = 1.0, ticks: tuple[float, ...] = (0, 0.25, 0.5, 0.75, 1.0),
                 fmt: str = "{:.2f}") -> str:
    """Horizontal grouped bars on a 0-vmax axis, value labels at bar ends, legend on top."""
    left, right, top, bar, gap, group_gap = 190, 60, 92, 14, 2, 18
    width = 760
    plot_w = width - left - right
    gh = len(series) * (bar + gap) - gap
    height = top + len(groups) * (gh + group_gap) + 56
    x = lambda v: left + v / vmax * plot_w  # noqa: E731
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'font-family="Inter, Helvetica, Arial, sans-serif" role="img" aria-label="{escape(title)}">',
           f'<rect width="{width}" height="{height}" fill="{SURFACE}"/>',
           f'<text x="24" y="30" font-size="17" font-weight="600" fill="{TEXT}">{escape(title)}</text>',
           f'<text x="24" y="52" font-size="12.5" fill="{MUTED}">{escape(subtitle)}</text>']
    lx = left
    for (name, _), color in zip(series, SERIES):          # legend, one row above the plot
        out.append(f'<rect x="{lx}" y="64" width="10" height="10" rx="2" fill="{color}"/>')
        out.append(f'<text x="{lx + 15}" y="73" font-size="12" fill="{TEXT}">{escape(name)}</text>')
        lx += 22 + 7.2 * len(name)
    plot_bottom = height - 56
    for t in ticks:                                       # recessive grid
        out.append(f'<line x1="{x(t):.1f}" y1="{top - 6}" x2="{x(t):.1f}" y2="{plot_bottom - group_gap + 6}" '
                   f'stroke="{GRID}" stroke-width="1"/>')
        out.append(f'<text x="{x(t):.1f}" y="{plot_bottom - group_gap + 22}" font-size="11" fill="{MUTED}" '
                   f'text-anchor="middle">{fmt.format(t)}</text>')
    y = top
    for gi, g in enumerate(groups):
        out.append(f'<text x="{left - 12}" y="{y + gh / 2 + 4:.1f}" font-size="12.5" fill="{TEXT}" '
                   f'text-anchor="end">{escape(g)}</text>')
        for (name, vals), color in zip(series, SERIES):
            v = vals[gi]
            w = max(v / vmax * plot_w, 1)
            out.append(f'<path d="M{left},{y} h{w - 4:.1f} a4,4 0 0 1 4,4 v{bar - 8} a4,4 0 0 1 -4,4 h{-(w - 4):.1f} z" '
                       f'fill="{color}"><title>{escape(g)}, {escape(name)}: {fmt.format(v)}</title></path>')
            out.append(f'<text x="{left + w + 5:.1f}" y="{y + bar - 3}" font-size="11" fill="{TEXT}">{fmt.format(v)}</text>')
            y += bar + gap
        y += group_gap - gap
    out.append(f'<text x="24" y="{height - 14}" font-size="11" fill="{MUTED}">{escape(note)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> int:
    real = json.loads((RESULTS / "recall_at_k_ollama-nomic-embed-text.json").read_text())
    fresh = json.loads((RESULTS / "retrieval_fresh_check.json").read_text())
    order = ["bm25", "dense", "hybrid", "bm25_title"]
    rt = real["retrievers"]
    OUT.mkdir(parents=True, exist_ok=True)
    charts = {
        "c6_recall_by_retriever.svg": grouped_bars(
            "C6 recall@k by retriever (real embeddings)",
            f"{real['n_queries']} labelled queries over {real['n_chunks']} dev chunks; dense = {real['embed']}",
            [NAMES[r] for r in order],
            [(f"recall@{k}", [rt[r][f"recall@{k}"] for r in order]) for k in (1, 3, 5)],
            "Source: results/recall_at_k_ollama-nomic-embed-text.json. BM25 + title was designed after seeing BM25's misses on these queries."),
        "c6_recall3_by_style.svg": grouped_bars(
            "C6 recall@3: literal vs paraphrased queries",
            "15 literal and 15 paraphrased queries; dense helps on paraphrases, BM25 + title on both",
            [NAMES[r] for r in order],
            [(s, [rt[r]["by_style"][s]["recall@3"] for r in order]) for s in ("literal", "paraphrase")],
            "Source: results/recall_at_k_ollama-nomic-embed-text.json (n = 15 per style: one query = 0.07)."),
    }
    kinds = sorted(fresh["retrievers"]["bm25"]["by_kind"])
    fk = fresh["retrievers"]
    charts["c6_fresh_check_by_kind.svg"] = grouped_bars(
        "Fresh-query check: recall@3 by query kind",
        f"{fresh['n_queries']} template-generated queries not used to design BM25 + title (same 47 dev documents)",
        [f"{k} (n={fk['bm25']['by_kind'][k]['n']})" for k in kinds],
        [(NAMES[r], [fk[r]["by_kind"][k]["recall@3"] for k in kinds]) for r in ("bm25", "bm25_title")],
        "Source: results/retrieval_fresh_check.json (python -m scripts.retrieval_fresh_check).")
    for name, svg in charts.items():
        (OUT / name).write_text(svg)
        print(f"wrote {OUT / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
