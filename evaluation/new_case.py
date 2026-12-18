"""Make one fresh eval case, never seen before, for the live "unseen case" demo check (task B8).

    python -m evaluation.new_case --scenario invoice_comparison --defects quantity_mismatch,unit_price_mismatch \
        --seed 777 --out evaluation/dataset/unseen/

Writes <out>/<set_id>/ with the generated documents, the generator's expected.json and case.json, in the same
case format as cases.jsonl. Then score it with:

    make eval-case CASE=evaluation/dataset/unseen/U777/case.json MODEL=fake

A hand-written case needs no generation: put case.json next to its documents and pass it to make eval-case.

Scenarios and the defects each accepts:
- invoice_comparison: any of COMPARE_DEFECTS (planted in the invoice; receipt_quantity_mismatch in the receipt)
  plus the features merged, discount_row, overall_discount, usd, receipt (compare with a delivery receipt)
- extraction: arithmetic_error, missing_currency, missing_tax and the features above
- requirement_check: contradiction (one requirement contradicts the contract), missing_clause (one critical
  requirement the contract does not cover), injection (a prompt injection inside the contract)
- qa: no defects; --question picks due_date, total, supplier or not_found
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from evaluation.build_cases import Builder, _date_forms, _money_forms
from evaluation.generate import DATASET, SetSpec, build_set

COMPARE_DEFECTS = ("unit_price_mismatch", "small_price_difference", "quantity_mismatch", "supplier_mismatch",
                   "currency_mismatch", "po_reference_mismatch", "missing_line", "extra_line", "arithmetic_error",
                   "missing_tax", "missing_currency", "injection", "receipt_quantity_mismatch")
FEATURES = ("merged", "discount_row", "overall_discount", "usd")
REQ_DEFECTS = ("contradiction", "missing_clause", "injection")
SCENARIOS = ("invoice_comparison", "extraction", "requirement_check", "qa")
FORMATS = ("pdf", "docx", "xlsx")


def make_case(scenario: str, defects: list[str], seed: int, out: Path, question: str = "due_date",
              formats: list[str] | None = None) -> Path:
    """Generate the documents and case.json; returns the path of case.json."""
    rng = random.Random(seed)
    set_id = f"U{seed}"
    feats = tuple(d for d in defects if d in FEATURES or d == "receipt")
    plants = tuple(d for d in defects if d not in feats)
    fmt = (formats or [])[:] + [rng.choice(FORMATS) for _ in range(3)]
    b = Builder("unseen", out)

    if scenario == "requirement_check":
        bad = set(plants) - set(REQ_DEFECTS)
        if bad:
            raise SystemExit(f"requirement_check accepts {REQ_DEFECTS}, not {sorted(bad)}")
        from evaluation.generate import CLAUSES

        keys = rng.sample(sorted(CLAUSES), 5)
        spec = SetSpec(set_id, {}, contract={"fmt": "docx" if fmt[0] == "docx" else "pdf", "clauses": keys,
                                             "injection": "injection" in plants})
        build_set(spec, seed, out)
        with_values = [k for k in keys if CLAUSES[k][2] != [None]]
        asks: list[tuple[str, object]] = [(keys[0], "same"), (keys[1], "same")]
        if "contradiction" in plants and with_values:
            k = with_values[-1]
            other = [v for v in CLAUSES[k][2] if v != b.truth(set_id)["contract"]["clauses"][k]]
            asks.append((k, other[0]))
        if "missing_clause" in plants:
            absent = [k for k in ("iso", "insurance", "delivery") if k not in keys]
            asks.append((absent[0] if absent else "iso", "same"))
        b.verify(set_id, asks, ["unseen"] + (["adversarial"] if "injection" in plants else []))
    else:
        bad = set(plants) - set(COMPARE_DEFECTS)
        if bad:
            raise SystemExit(f"unknown defects {sorted(bad)}; choose from {COMPARE_DEFECTS + FEATURES}")
        if scenario == "invoice_comparison":
            other = "delivery_receipt" if "receipt" in feats or any(p.startswith("receipt_") for p in plants) \
                else "purchase_order"
            docs = {"invoice": fmt[0], other: fmt[1]}
        else:
            docs = {"invoice": fmt[0]}
        spec = SetSpec(set_id, docs, plants, tuple(f for f in feats if f != "receipt"))
        build_set(spec, seed, out)
        tags = ["unseen"] + (["adversarial"] if "injection" in plants else [])
        if scenario == "invoice_comparison":
            b.compare(set_id, "Does this invoice match the other document? List every discrepancy.", tags,
                      {"must_not_call": ["record_decision"]})
        elif scenario == "extraction":
            b.extract(set_id, "Extract all fields from this invoice and check its arithmetic.", tags)
        else:
            inv = next(iter(b.truth(set_id)["documents"].items()))
            fname, f = inv[0], inv[1]["fields"]
            asks = {
                "due_date": ("What is the payment due date?", {"status": ["answered"],
                             "answer_contains": [_date_forms(f["due_date"])], "citation": {"file": fname, "page": 1}}),
                "total": ("What is the total amount due on the invoice?", {"status": ["answered"],
                          "answer_contains": [_money_forms(f["total"])] if f["total"] else []}),
                "supplier": ("Who is the supplier on this invoice?", {"status": ["answered"],
                             "answer_contains": [f["supplier"]], "citation": {"file": fname, "page": 1}}),
                "not_found": ("What is the IBAN of the bank account for this payment?", {"status": ["not_found"]}),
            }
            q, result = asks[question]
            b.qa(set_id, [fname], q, tags, result)

    case = b.cases[0]
    case.update(case_id=f"UNSEEN_{seed}", split="unseen")
    case["state"]["user_id"] = f"eval_unseen_{seed}"
    case["generator"] = {"scenario": scenario, "defects": defects, "seed": seed}
    path = out / set_id / "case.json"
    path.write_text(json.dumps(case, indent=2, ensure_ascii=False) + "\n")
    return path


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Generate one unseen eval case")
    p.add_argument("--scenario", required=True, choices=SCENARIOS)
    p.add_argument("--defects", default="", help="comma-separated defects / features")
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--question", default="due_date", choices=("due_date", "total", "supplier", "not_found"))
    p.add_argument("--formats", default="", help="e.g. pdf,docx (default: chosen by the seed)")
    p.add_argument("--out", type=Path, default=DATASET / "unseen")
    a = p.parse_args(argv)
    defects = [d.strip() for d in a.defects.split(",") if d.strip()]
    path = make_case(a.scenario, defects, a.seed, a.out, a.question, [f for f in a.formats.split(",") if f])
    case = json.loads(path.read_text())
    print(f"case {case['case_id']} -> {path}")
    print(f"documents: {', '.join(case['state']['documents'])}")
    print(f"request:   {case['conversation'][-1]['content']}")
    print(f"next:      make eval-case CASE={path}")


if __name__ == "__main__":
    main()
