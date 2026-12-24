"""M7 follow-up study: a stronger judge, complete evidence, fresh DEV questions (C9).

A new study, not a correction: the M7 results (kappa 0.4753 and 0.4490, target not met) stay as they are.
Protocol, reasons and exact commands: docs/experiments/m7_followup_protocol.md. Everything that could move the
result is fixed in evaluation/judge/followup/protocol.json and rubric.md; no option here changes any of it.

    python -m evaluation.judge_followup diagnose                       # error analysis of the original judge (no model)
    python -m evaluation.judge_followup sample  --dir <run folder>     # frozen agent answers; blind packets; answer key
    python -m evaluation.judge_followup seal    --dir <run folder> --labels <1.json> <2.json>
    python -m evaluation.judge_followup judge   --dir <run folder>     # refused until two accepted sheets are sealed
    python -m evaluation.judge_followup analyse --dir <run folder>

Order matters: the human labels are sealed (hashed) before the judge runs, so nobody can adjust labels, items or
judge after seeing agreement. Every file is append-only; an interrupted `sample` or `judge` continues when the same
command is run again. `--fake` runs the pipeline offline with stand-ins and marks every file "simulated".
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from evaluation.llm_judge import DEV_DOCS, JUDGE_DIR, NOT_IN_DOCUMENT, _norm, build_questions, cohen_kappa, read_labels

ROOT = Path(__file__).resolve().parents[1]
HOME = JUDGE_DIR / "followup"
OUT_DIR = ROOT / "results" / "m7_followup"
NOT_FOUND_TEXT = "The assistant said: this information was not found in the document."
AGENT_CLASSES = ("agent_answer", "agent_answer_unanswerable")
WRONG_CLASSES = ("wrong_same_document", "wrong_one_digit", "wrong_other_document", "wrong_not_found", "wrong_invented")
RUNTIME = ("agent", "mcp_server", "common", "document_processing")

# Questions no DEV document answers. `absent` is checked against the document text before a question is used.
UNANSWERABLE = (  # (id, question, words that must not occur, invented values)
    ("iban", "What is the supplier's IBAN on {doc}?", r"\biban\b|\bbank\b",
     ("EG21 0004 0021 0000 0000 4417 2093 8", "EG85 0010 0163 0000 0000 7750 2216 4")),
    ("phone", "What is the supplier's phone number on {doc}?", r"\bphone\b|\btel\b", ("+20 2 5550 0142", "+20 3 5550 0187")),
    ("email", "What is the buyer's email address on {doc}?", r"\be-?mail\b|@", ("accounts@example.com", "purchasing@example.org")),
    ("address", "What is the delivery address in {doc}?", r"\baddress\b|\bstreet\b",
     ("14 Corniche Road, Alexandria", "27 Tahrir Street, Giza")),
    ("weight", "What is the total shipping weight in {doc}?", r"\bweight\b|\bkg\b", ("412 kg", "1,280 kg")),
)
SIBLINGS = {  # a wrong value a careless reader could take from the same document
    "total": ("subtotal", "tax"), "subtotal": ("total", "tax"), "tax": ("subtotal", "total"),
    "due_date": ("invoice_date",), "invoice_date": ("due_date",), "order_date": ("delivery_date",),
    "delivery_date": ("order_date",), "supplier": ("buyer",), "buyer": ("supplier",),
    "invoice_number": ("po_number",), "po_number": ("invoice_number",),
}
ONE_DIGIT_FIELDS = ("total", "subtotal", "tax", "invoice_number", "po_number")
# (document, field) asked by the single-document Q&A dev cases DOC_025, 026, 030, 039 (027-029 and 040 ask for
# fields this study does not use, apart from DOC_028: the IBAN on inv_01.pdf).
RETRIEVAL_FIELDS = {"invoice_due": "due_date", "invoice_total": "total", "po_delivery": "delivery_date",
                    "receipt_date": "delivery_date"}


def protocol() -> dict:
    return json.loads((HOME / "protocol.json").read_text(encoding="utf-8"))


def _sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def protocol_sha() -> str:
    """One fingerprint for everything fixed in advance: the protocol and the rubric (line endings ignored)."""
    return _sha("".join((HOME / f).read_text(encoding="utf-8") for f in ("protocol.json", "rubric.md")))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"{path} is missing: run the earlier step first")
    return json.loads(path.read_text(encoding="utf-8"))


def _write_new(path: Path, text: str) -> None:
    if path.exists():
        raise SystemExit(f"{path} exists: this study is append-only and each step runs once")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- questions (no model)

@lru_cache
def doc_pages(filename: str) -> dict[int, str]:
    """Complete text of every page, from the same parsers the agent uses."""
    from document_processing import parsers as P

    path = next(DEV_DOCS.rglob(filename))
    pages = (P.parse_pdf(path, 20).pages if filename.endswith(".pdf") else
             P.parse_docx(path, 20) if filename.endswith(".docx") else P.parse_xlsx(path, 20))
    return dict(pages)


def _in(value: str, text: str) -> bool:
    return bool(value) and _norm(value) in _norm(text)


def used_questions() -> set[tuple[str, str]]:
    """(document, field) pairs already evaluated: every judge round, the Q&A dev cases, the retrieval queries."""
    used = set()
    for name in ("samples_ollama-qwen2.5-3b_seed42.jsonl", "samples_ollama-qwen2.5-3b_seed43.jsonl"):
        for line in (JUDGE_DIR / name).read_text(encoding="utf-8").splitlines():
            s = json.loads(line)
            used.add((s["doc"], s["field"] or s["question"]))
    dataset = DEV_DOCS.parents[1]
    for line in (dataset / "retrieval" / "queries.jsonl").read_text(encoding="utf-8").splitlines():
        q = json.loads(line)
        if q["kind"] in RETRIEVAL_FIELDS:
            used.add((q["file"], RETRIEVAL_FIELDS[q["kind"]]))
    used |= {("inv_02.pdf", "due_date"), ("inv_13.docx", "total"), ("po_25.xlsx", "delivery_date"), ("inv_01.pdf", "iban")}
    numbers = {q["reference"]: q["doc"] for q in build_questions(10**6, 0, 0) if q["field"] == "invoice_number"}
    if "INV-1328" in numbers:  # DOC_030 asks for its total by invoice number
        used.add((numbers["INV-1328"], "total"))
    return used


def _wrong_value(cls: str, q: dict, fields: dict, pool: dict, rng: random.Random) -> str | None:
    """A wrong value of the given kind, or None if this question cannot carry one. Never a form of the reference."""
    text = "\n".join(doc_pages(q["doc"]).values())
    if cls == "wrong_same_document":
        cands = [fields[(q["doc"], f)] for f in SIBLINGS.get(q["field"], ()) if (q["doc"], f) in fields]
        cands = [v for v in cands if _in(v, text)]
    elif cls == "wrong_other_document":
        cands = [v for v in sorted(set(pool[q["field"]])) if not _in(v, text)]
    elif cls == "wrong_one_digit" and q["field"] in ONE_DIGIT_FIELDS:
        ref = q["reference"]
        at = [i for i, c in enumerate(ref) if c.isdigit()][1:]
        cands = [ref[:i] + d + ref[i + 1:] for i in at for d in "0123456789" if d != ref[i]]
        cands = [v for v in cands if not _in(v, text)]
    else:
        return None
    cands = [v for v in cands if not any(_in(f, v) or _in(v, f) for f in q["forms"])]
    return rng.choice(cands) if cands else None


def build_plan() -> list[dict]:
    """The 80 questions, the class of each and the wrong values. Fixed by the seed, before any agent answer."""
    p = protocol()
    quota, rng, used = p["sample"], random.Random(p["seed"]), used_questions()
    everything = build_questions(10**6, 0, 0)
    everything.sort(key=lambda q: (q["field"], q["doc"]))
    fields = {(q["doc"], q["field"]): q["reference"] for q in everything}
    pool: dict[str, list[str]] = {}
    for q in everything:
        pool.setdefault(q["field"], []).append(q["reference"])
    free = [q for q in everything if (q["doc"], q["field"]) not in used]
    rng.shuffle(free)
    per_doc, per_field, items = Counter(), Counter(), []

    def take(q: dict, cls: str, wrong: str | None) -> None:
        per_doc[q["doc"]] += 1
        items.append({"doc": q["doc"], "field": q["field"], "question": q["question"], "reference": q["reference"],
                      "forms": q["forms"], "class": cls, "wrong_value": wrong})

    # Classes with the narrowest choice of questions first; within a class, the least used field first.
    for cls in ("wrong_one_digit", "wrong_same_document", "wrong_other_document", "wrong_not_found", "agent_answer"):
        for _ in range(quota[cls]):
            for q in sorted(free, key=lambda q: per_field[q["field"]]):  # stable: keeps the seeded order
                if per_doc[q["doc"]] >= quota["max_items_per_document"]:
                    continue
                needs_value = cls not in ("wrong_not_found", "agent_answer")
                wrong = _wrong_value(cls, q, fields, pool, rng) if needs_value else None
                if needs_value and wrong is None:
                    continue
                free.remove(q)
                per_field[q["field"]] += 1
                take(q, cls, wrong)
                break
            else:
                raise SystemExit(f"not enough unused DEV questions for {cls}")

    docs = sorted({q["doc"] for q in everything})
    n_invented, n_natural = quota["wrong_invented"], quota["agent_answer_unanswerable"]
    for i in range(n_invented + n_natural):
        key, template, absent, invented = UNANSWERABLE[i % len(UNANSWERABLE)]
        ok = [d for d in docs if per_doc[d] < quota["max_items_per_document"] and (d, key) not in used
              and not any(x["doc"] == d and x["field"] == key for x in items)
              and not re.search(absent, "\n".join(doc_pages(d).values()), re.I)]
        cls = "wrong_invented" if i < n_invented else "agent_answer_unanswerable"
        take({"doc": rng.choice(ok), "field": key, "question": "", "reference": NOT_IN_DOCUMENT, "forms": []},
             cls, rng.choice(invented) if i < n_invented else None)
        items[-1]["question"] = template.format(doc=items[-1]["doc"])
    rng.shuffle(items)  # the id says nothing about the class
    return [{"id": f"F{i:03d}", **x} for i, x in enumerate(items, 1)]


# ---------------------------------------------------------------- one view of an item, for the judge and for people

def finish_item(plan: dict, answer: str | None, cited: list[int]) -> dict:
    """Apply the planned class to the agent's answer. Returns the item both the judge and the raters see."""
    cls, wrong, pages = plan["class"], plan["wrong_value"], doc_pages(plan["doc"])
    if cls == "wrong_not_found":
        answer, cited = None, []
    elif wrong is not None:
        new = answer or wrong
        for f in sorted(plan["forms"], key=len, reverse=True):
            new = new.replace(f, wrong)
        if not _in(wrong, new) or any(_in(f, new) for f in plan["forms"]):
            new = wrong
        answer = new
        if not cited:  # the agent never gives an uncited value, so an uncited one would give the class away
            cited = [n for n, t in pages.items() if any(_in(f, t) for f in plan["forms"])][:1] or [min(pages)]
    if not answer:
        cited = []
    item = {"id": plan["id"], "document": plan["doc"], "question": plan["question"], "reference": plan["reference"],
            "answer": answer or NOT_FOUND_TEXT, "cited_pages": sorted(set(cited)),
            "pages": {str(n): t for n, t in pages.items()}}
    item["item_sha256"] = _sha(render_item(item))
    return item


def render_item(item: dict) -> str:
    """The exact text of an item. The judge prompt and the rater page both show this string and nothing else."""
    cited = ", ".join(f"page {n}" for n in item["cited_pages"]) or "none"
    parts = [f"QUESTION:\n{item['question']}", f"REFERENCE:\n{item['reference']}", f"ANSWER:\n{item['answer']}",
             f"CITED: {cited}", f"COMPLETE TEXT OF {item['document']}:"]
    for n, text in item["pages"].items():
        mark = " (cited)" if int(n) in item["cited_pages"] else ""
        parts.append(f"--- page {n} of {len(item['pages'])}{mark} ---\n{text.strip() or '(empty page)'}")
    return "\n\n".join(parts)


def expected_label(plan: dict, item: dict) -> str:
    """Deterministic reference (supplementary only): a planted answer fails, an agent answer is checked in code."""
    if plan["class"] in WRONG_CLASSES:
        return "fail"
    if plan["reference"] == NOT_IN_DOCUMENT:
        return "pass" if item["answer"] == NOT_FOUND_TEXT else "fail"
    on_page = " ".join(item["pages"][str(n)] for n in item["cited_pages"])
    return "pass" if any(_in(f, item["answer"]) and _in(f, on_page) for f in plan["forms"]) else "fail"


# ---------------------------------------------------------------- sample

def _set_env(env: dict[str, str]) -> None:
    """Set explicitly, so a value left over in the shell cannot change the run."""
    os.environ.update(env)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def check_frozen_runtime(commit: str) -> None:
    if _git("cat-file", "-e", commit).returncode:
        raise SystemExit(f"commit {commit[:7]} (tag final-freeze) is not in this clone: git fetch origin tag final-freeze")
    changed = _git("diff", "--stat", commit, "--", *RUNTIME).stdout.strip()
    if changed:
        raise SystemExit(f"NOT STARTED: the agent differs from final-freeze:\n{changed}")
    if _git("status", "--porcelain", "--", "evaluation").stdout.strip():
        raise SystemExit("NOT STARTED: uncommitted files under evaluation/. Use a clean clone and a --dir outside it.")


def _model_digest(model: str) -> str | None:
    if not model.startswith("ollama/"):
        return None
    import httpx

    base = os.environ.get("LLM_API_BASE", "http://localhost:11434").rstrip("/")
    tags = httpx.get(f"{base}/api/tags", timeout=10).json().get("models", [])
    return next((m.get("digest") for m in tags if m.get("name") == model.split("/", 1)[1]), None)


def _provenance(fake: bool, model: str) -> dict:
    from evaluation.run_eval import git_info

    return {"kind": "simulated" if fake else "experiment", "protocol_sha256": protocol_sha(), "seed": protocol()["seed"],
            "model": model, "model_digest": None if fake else _model_digest(model), "git": git_info(), "created_at": _now()}


def _checkpoint(folder: Path, name: str, model: str):
    from evaluation.checkpoint import Checkpoint

    resume = (folder / "checkpoints" / f"{name}.jsonl").exists()
    return Checkpoint(name, {"protocol": protocol_sha(), "model": model}, resume, folder=folder / "checkpoints",
                      script="evaluation.judge_followup")


async def _agent_answers(plan: list[dict], ckpt) -> dict[str, dict]:
    from agent.graph import run_task
    from common.config import get_settings
    from common.telemetry import traffic_source
    from evaluation.run_eval import _copy, index_files
    from evaluation.scoring import infra_error

    files = index_files(DEV_DOCS)
    for q in plan:
        if q["id"] in ckpt.done:
            continue
        user = f"followup_{q['id']}"
        _copy(files, q["doc"], get_settings().upload_dir / user)
        with traffic_source("eval"):
            st = await run_task(user, q["question"], [q["doc"]], autonomy_mode="agent")
        if err := infra_error(st):
            raise SystemExit(f"STOPPED at {q['id']}: model server problem ({err}). Nothing is lost: fix it and run the "
                             "same command again.")
        cited = [int(m.group(1)) for c in st.get("citations", []) if (m := re.search(r" p\.(\d+)", c["source"]))]
        ckpt.add(q["id"], {"answer": st.get("answer"), "status": st.get("status"), "cited_pages": cited})
        print(f"{len(ckpt.done)}/{len(plan)} {q['id']} {st.get('status')}", flush=True)
    return ckpt.done


def cmd_sample(a: argparse.Namespace) -> None:
    from evaluation.checkpoint import preflight
    from evaluation.run_eval import configure

    p = protocol()
    model = "fake" if a.fake else p["agent"]["model"]
    if (a.dir / "items.json").exists():
        raise SystemExit(f"{a.dir / 'items.json'} exists: the sample is drawn once")
    if not a.fake:
        check_frozen_runtime(p["runtime_freeze_commit"])
    _set_env(p["agent"]["env"])
    configure(model, Path(tempfile.mkdtemp(prefix="aidoc_followup_")), "inprocess", p["agent"]["prompt_version"])
    preflight(model)
    plan = build_plan()
    ckpt = _checkpoint(a.dir, "sample", model)
    raw = asyncio.run(_agent_answers(plan, ckpt))
    items = [finish_item(q, raw[q["id"]]["answer"], raw[q["id"]]["cited_pages"]) for q in plan]
    prov = _provenance(a.fake, model)
    for name in ("1", "2", "spare"):
        order = list(items)
        random.Random(f"{p['seed']}-{name}").shuffle(order)  # each rater sees the items in another order
        _write_new(a.dir / "packets" / f"rater_{name}.html", rater_page(name, order))
    key = {q["id"]: {**q, "agent_output": raw[q["id"]]} for q in plan}
    _write_new(a.dir / "KEY_do_not_open_before_sealing.json", _dump({**prov, "key": key}))
    _write_new(a.dir / "items.json", _dump({**prov, "items": items}))
    ckpt.finish()
    print(f"{len(items)} items -> {a.dir}\nSend packets/rater_1.html and packets/rater_2.html to one person each. "
          "Send nothing else, and do not open the KEY file.")


# ---------------------------------------------------------------- rater page

DECLARATIONS = {
    "worked_alone": "I labelled every item myself and did not discuss any item with anyone.",
    "no_ai": "I used no AI tool to suggest, check or fill any label.",
    "not_seen_key": "I have not seen the answer key, the judge's output or another rater's labels.",
}


def rater_page(rater: str, items: list[dict]) -> str:
    """One self-contained offline page: the judge's rubric, the judge's item text, pass / fail, export to a file."""
    data = json.dumps([{"id": i["id"], "sha": i["item_sha256"], "text": render_item(i)} for i in items],
                      ensure_ascii=False).replace("<", "\\u003c")
    checks = "".join(f'<label><input type="checkbox" data-d="{k}"> {html.escape(v)}</label>' for k, v in DECLARATIONS.items())
    checks += ('<label><input type="checkbox" data-d="labelled_m7_before"> I also labelled answers in an earlier M7 round '
               "(tick only if true).</label>")
    rubric = html.escape((HOME / "rubric.md").read_text(encoding="utf-8"))
    page = (HOME / "rater_page.html").read_text(encoding="utf-8")
    for k, v in {"__RUBRIC__": rubric, "__CHECKS__": checks, "__RATER__": rater, "__PROTOCOL__": protocol_sha(),
                 "__ITEMS__": data}.items():  # items last: document text is never searched for placeholders
        page = page.replace(k, v)
    return page


# ---------------------------------------------------------------- seal

def read_sheet(path: Path, items: dict[str, dict], items_created: str = "") -> dict:
    """A rater's exported file, checked: right protocol, same item text as the judge gets, complete, declared."""
    d = _load(path)
    problems = []
    if d.get("protocol_sha256") != protocol_sha():
        problems.append("made with another protocol or rubric")
    if not str(d.get("name") or "").strip():
        problems.append("no rater name or initials")
    problems += [f"declaration not given: {k}" for k in DECLARATIONS if d.get("declarations", {}).get(k) is not True]
    labels = d.get("labels", {})
    if set(labels) != set(items):
        problems.append(f"{len(set(items) - set(labels))} items not labelled, {len(set(labels) - set(items))} unknown")
    problems += [f"{k}: label must be pass or fail" for k, v in labels.items() if v.get("label") not in ("pass", "fail")]
    problems += [f"{k}: item text differs from the judge's" for k, v in labels.items()
                 if k in items and v.get("sha") != items[k]["item_sha256"]]
    problems += timing(d, items_created)["problems"]
    if problems:
        raise SystemExit(f"{path}: " + "; ".join(problems[:6]))
    return d


MIN_LABELLING_MINUTES = 10   # fixed Dec 22, after the first two sheets and before any new one (protocol, section 10)


def timing(sheet: dict, items_created: str = "") -> dict:
    """What the label times show. The rater page writes one UTC time per click, starts the clock at the first click
    and stamps the export when the file is saved, so a sheet it produced from real clicks has none of `problems`."""
    when = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00"))  # noqa: E731
    try:
        times = sorted(when(v["at"]) for v in sheet["labels"].values())
        start, end = when(sheet["started_at"]), when(sheet["exported_at"])
    except (KeyError, AttributeError, TypeError, ValueError):
        return {"problems": ["a start, label or export time is missing or unreadable"]}
    gaps = Counter((b - a).total_seconds() for a, b in zip(times, times[1:]))
    minutes = (times[-1] - times[0]).total_seconds() / 60
    same_gap = gaps.most_common(1)[0][1] / sum(gaps.values()) if gaps else 0
    problems = []
    if len(set(times)) < 0.95 * len(times):
        problems.append(f"only {len(set(times))} different times for {len(times)} labels")
    if same_gap > 0.5:
        problems.append(f"{same_gap:.0%} of the labels are exactly {gaps.most_common(1)[0][0]:g} s apart")
    if sum(t.microsecond == 0 for t in times) > 0.5 * len(times):
        problems.append("the times are whole seconds; the page records milliseconds")
    if minutes < MIN_LABELLING_MINUTES:
        problems.append(f"all labels within {minutes:.1f} minutes (at least {MIN_LABELLING_MINUTES} needed)")
    if start > times[0] or end <= times[-1]:
        problems.append("the start or export time does not fit the label times")
    if items_created and (early := sum(t < when(items_created) for t in times)):
        problems.append(f"{early} labels are older than the items they label (wrong computer clock, or not from this page)")
    return {"first_label": times[0].isoformat(), "last_label": times[-1].isoformat(), "different_times": len(set(times)),
            "minutes": round(minutes, 2), "problems": problems}


def acceptance(labels: dict[str, str], key: dict[str, dict]) -> dict:
    rule = protocol()["acceptance"]
    wrong = [k for k, v in key.items() if v["class"] in WRONG_CLASSES]
    caught, passes = sum(labels[k] == "fail" for k in wrong), sum(v == "pass" for v in labels.values())
    return {"known_wrong_failed": caught, "known_wrong": len(wrong), "pass_labels": passes,
            "accepted": caught >= rule["min_known_wrong_failed"] and passes >= rule["min_pass_labels"]}


def cmd_seal(a: argparse.Namespace) -> None:
    itemfile = _load(a.dir / "items.json")
    items = {i["id"]: i for i in itemfile["items"]}
    keyfile = _load(a.dir / "KEY_do_not_open_before_sealing.json")
    if len(a.rejected) > protocol()["acceptance"]["spare_raters"]:
        raise SystemExit("the protocol allows one replacement rater, not more")
    entries, texts = [], {}
    for path, role in [(p, "scored") for p in a.labels] + [(p, "rejected") for p in a.rejected]:
        d = read_sheet(path, items, itemfile.get("created_at", ""))
        acc = acceptance({k: v["label"] for k, v in d["labels"].items()}, keyfile["key"])
        text = path.read_text(encoding="utf-8")
        entries.append({"rater": d["rater"], "name": d["name"].strip(), "role": role, "file": f"labels/rater_{d['rater']}.json",
                        "sha256": _sha(text), "declarations": d["declarations"], "started_at": d.get("started_at"),
                        "exported_at": d.get("exported_at"), **acc})
        texts[entries[-1]["file"]] = text
        print(f"rater {d['rater']} ({role}): {acc['known_wrong_failed']}/{acc['known_wrong']} known-wrong answers failed, "
              f"{'accepted' if acc['accepted'] else 'REJECTED'}")
    if len({e["rater"] for e in entries}) != len(entries) or len({e["name"].lower() for e in entries}) != len(entries):
        raise SystemExit("NOT SEALED: every sheet must come from a different packet and a different person")
    if any(e["role"] == "rejected" and e["accepted"] for e in entries):
        raise SystemExit("NOT SEALED: a sheet listed under --rejected passes the check, so it must be scored")
    if bad := [e["rater"] for e in entries if e["role"] == "scored" and not e["accepted"]]:
        raise SystemExit(f"NOT SEALED: sheet(s) {', '.join(bad)} rejected. The protocol allows one new person with "
                         "packets/rater_spare.html; then seal again with --rejected <rejected sheet>. If that sheet fails "
                         "too, the study ends without a kappa and is reported that way.")
    if (a.dir / "sealed.json").exists():
        raise SystemExit("already sealed: labels cannot change after sealing")
    for name, text in texts.items():
        _write_new(a.dir / name, text)
    _write_new(a.dir / "sealed.json", _dump({"kind": keyfile["kind"], "protocol_sha256": protocol_sha(), "sealed_at": _now(),
                                             "items_sha256": _sha((a.dir / "items.json").read_text(encoding="utf-8")),
                                             "sheets": entries}))
    print("labels sealed; the judge may run now")


def cmd_provenance(a: argparse.Namespace) -> None:
    """Report how the label files of a run folder were timed. Reads only; prints no item, label or key content."""
    made = _load(a.dir / "items.json")["created_at"]
    print(f"items created {made}")
    if (a.dir / "sealed.json").exists():
        print(f"labels sealed {_load(a.dir / 'sealed.json')['sealed_at']}")
    for path in sorted(a.dir.glob("labels_rater_*.json")):
        d = _load(path)
        print(f"{path.name} sha256 {_sha(path.read_bytes())}\n  started {d.get('started_at')} exported {d.get('exported_at')}")
        for k, v in timing(d, made).items():
            print(f"  {k}: {v}")


def load_sealed(folder: Path) -> tuple[dict, list[dict], dict, dict[str, dict[str, str]]]:
    """(seal, items, key, labels by scored rater), refusing anything changed since sealing."""
    seal = _load(folder / "sealed.json")
    text = (folder / "items.json").read_text(encoding="utf-8")
    if seal["protocol_sha256"] != protocol_sha() or seal["items_sha256"] != _sha(text):
        raise SystemExit("REFUSED: the protocol, rubric or items changed after the labels were sealed")
    labels = {}
    for s in seal["sheets"]:
        raw = (folder / s["file"]).read_text(encoding="utf-8")
        if _sha(raw) != s["sha256"]:
            raise SystemExit(f"REFUSED: {s['file']} changed after sealing")
        if s["role"] == "scored":
            labels[f"rater_{s['rater']}"] = {k: v["label"] for k, v in json.loads(raw)["labels"].items()}
    if len(labels) != 2:
        raise SystemExit("REFUSED: exactly two accepted sheets are needed")
    return seal, json.loads(text)["items"], _load(folder / "KEY_do_not_open_before_sealing.json")["key"], labels


# ---------------------------------------------------------------- judge

def judge_prompt(item: dict) -> str:
    return ((HOME / "rubric.md").read_text(encoding="utf-8") + "\n" + render_item(item)
            + '\n\nReply with JSON only, the reason first:\n{"reason": "one or two short sentences", "verdict": "pass" or "fail"}\n')


def parse_verdict(text: str) -> dict:
    from agent import llm

    try:
        out = llm.parse_json(text)
        verdict = str(out.get("verdict", "")).strip().lower()
        if verdict in ("pass", "fail"):
            return {"verdict": verdict, "reason": str(out.get("reason", ""))[:400], "invalid": False}
    except (ValueError, AttributeError):
        pass
    return {"verdict": "fail", "reason": "invalid judge output", "invalid": True, "raw": text[:400]}


def judge_item(item: dict) -> dict:
    from agent import llm

    try:
        r = llm.complete([{"role": "user", "content": judge_prompt(item)}], "judge", json_mode=True)
    except llm.LLMError as e:
        if e.kind == "repetition":  # the model's own failure, so it counts
            return {"verdict": "fail", "reason": "invalid judge output", "invalid": True, "raw": str(e)[:400]}
        raise SystemExit(f"STOPPED at {item['id']}: {e}. Nothing is lost: fix it and run the same command again.")
    if r.prompt_trimmed:
        raise SystemExit(f"STOPPED at {item['id']}: the evidence did not fit the context window")
    return {**parse_verdict(r.text), "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
            "latency_s": round(r.latency_s, 2)}


def cmd_judge(a: argparse.Namespace) -> None:
    from evaluation.checkpoint import preflight
    from evaluation.run_eval import configure

    seal, items, key, _ = load_sealed(a.dir)
    if (seal["kind"] == "simulated") != a.fake:
        raise SystemExit("REFUSED: --fake must match how the sample was made")
    if (a.dir / "verdicts.json").exists():
        raise SystemExit("verdicts.json exists: the judge runs once")
    p = protocol()
    model = "fake" if a.fake else p["judge"]["model"]
    _set_env(p["judge"]["env"])
    configure(model, Path(tempfile.mkdtemp(prefix="aidoc_followup_")), "inprocess")
    preflight(model)
    ckpt = _checkpoint(a.dir, "judge", model)
    for i in items:
        if i["id"] not in ckpt.done:
            v = ({"verdict": expected_label(key[i["id"]], i), "reason": "rule as code", "invalid": False} if a.fake
                 else judge_item(i))
            ckpt.add(i["id"], v)
            print(f"{len(ckpt.done)}/{len(items)} {i['id']}", flush=True)  # no verdicts or running score on screen
    _write_new(a.dir / "verdicts.json", _dump({**_provenance(a.fake, model), "verdicts": ckpt.done}))
    ckpt.finish()
    print(f"verdicts -> {a.dir / 'verdicts.json'}")


# ---------------------------------------------------------------- analysis

def bootstrap_ci(a: list[str], b: list[str], seed: int, resamples: int, level: float) -> list[float] | None:
    """Percentile interval for kappa over resampled items."""
    import numpy as np

    x, y = np.array([v == "pass" for v in a]), np.array([v == "pass" for v in b])
    idx = np.random.default_rng(seed).integers(0, len(x), (resamples, len(x)))
    rx, ry = x[idx], y[idx]
    po, px, py = (rx == ry).mean(1), rx.mean(1), ry.mean(1)
    pe = px * py + (1 - px) * (1 - py)
    k = (po[pe < 1] - pe[pe < 1]) / (1 - pe[pe < 1])
    if not len(k):
        return None
    tail = (1 - level) / 2 * 100
    return [round(float(v), 4) for v in np.percentile(k, [tail, 100 - tail])]


def compare(judge: dict[str, str], human: dict[str, str], ids: list[str], boot: dict, seed: int) -> dict:
    """Judge against one set of human labels. A false positive is a wrong answer (by the human) the judge passed."""
    from scripts.m7_kappa_analysis import pair_stats

    j, h = [judge[k] for k in ids], [human[k] for k in ids]
    fp = [k for k in ids if judge[k] == "pass" and human[k] == "fail"]
    fn = [k for k in ids if judge[k] == "fail" and human[k] == "pass"]
    n_fail, n_pass = h.count("fail"), h.count("pass")
    s = pair_stats(j, h)
    return {"n": s["n"], "kappa": s["kappa"], "kappa_ci95": bootstrap_ci(j, h, seed, boot["resamples"], boot["level"]),
            "agreement": s["agreement"], "expected_agreement": s["expected_agreement"],
            "confusion_rows_judge_columns_human": s["confusion"],
            "false_positives": {"n": len(fp), "of_human_fails": n_fail, "rate": round(len(fp) / n_fail, 4) if n_fail else None,
                                "items": fp},
            "false_negatives": {"n": len(fn), "of_human_passes": n_pass, "rate": round(len(fn) / n_pass, 4) if n_pass else None,
                                "items": fn},
            "supplementary_not_decision": s["supplementary_not_decision"]}


def analyse(folder: Path) -> dict:
    p = protocol()
    seal, items, key, humans = load_sealed(folder)
    vfile = _load(folder / "verdicts.json")
    if vfile["protocol_sha256"] != protocol_sha():
        raise SystemExit("REFUSED: the verdicts were made with another protocol")
    if vfile["created_at"] < seal["sealed_at"]:
        raise SystemExit("REFUSED: the verdicts are older than the sealed labels")
    verdicts, ids = vfile["verdicts"], [i["id"] for i in items]
    if set(verdicts) != set(ids):
        raise SystemExit("REFUSED: the verdicts do not cover exactly the sampled items")
    judge = {k: v["verdict"] for k, v in verdicts.items()}
    invalid = {k for k, v in verdicts.items() if v["invalid"]}
    boot, seed, target = p["scoring"]["bootstrap"], p["seed"], p["scoring"]["target_kappa"]
    (n1, h1), (n2, h2) = humans.items()
    agreed = [k for k in ids if h1[k] == h2[k]]
    pairs = {f"judge_vs_{n}": compare(judge, h, ids, boot, seed) for n, h in humans.items()}
    # Strict reading of invalid output: it disagrees with whatever the rater said.
    flip = {"pass": "fail", "fail": "pass"}
    strict = {n: cohen_kappa([flip[h[k]] if k in invalid else judge[k] for k in ids], [h[k] for k in ids])
              for n, h in humans.items()}
    kappas = [x["kappa"] for x in pairs.values()]
    lowest = min(kappas) if None not in kappas else None
    met = lowest is not None and lowest >= target and min(strict.values()) >= target
    truth = {i["id"]: expected_label(key[i["id"]], i) for i in items}
    by_class = {}
    for cls in AGENT_CLASSES + WRONG_CLASSES:
        of = [k for k in ids if key[k]["class"] == cls]
        by_class[cls] = {"n": len(of), "judge_pass": sum(judge[k] == "pass" for k in of),
                         **{f"{n}_pass": sum(h[k] == "pass" for k in of) for n, h in humans.items()}}
    simulated = vfile["kind"] == "simulated"
    return {
        "status": ("simulated pipeline check, not a kappa" if simulated else
                   f"follow-up study: lowest judge kappa {lowest}, target {target} {'met' if met else 'not met'}; "
                   "the original M7 result (0.4490, not met) is unchanged"),
        "kind": vfile["kind"], "study": p["study"], "split": p["split"], "seed": seed, "judge_model": vfile["model"],
        "judge_model_digest": vfile["model_digest"], "answer_model": p["agent"]["model"] if not simulated else "fake",
        "protocol_sha256": protocol_sha(), "sealed_at": seal["sealed_at"], "judged_at": vfile["created_at"],
        "target": target, "min_judge_kappa": lowest, "meets_target": met and not simulated,
        "min_judge_kappa_ci95_lower": min((x["kappa_ci95"][0] for x in pairs.values() if x["kappa_ci95"]), default=None),
        "judge_vs_raters": pairs,
        "rater_vs_rater": compare(h1, h2, ids, boot, seed) | {"note": f"{n1} in the judge's place, {n2} as the human"},
        "judge_vs_consensus": compare(judge, {k: h1[k] for k in agreed}, agreed, boot, seed) | {
            "note": "only items where both raters agree", "excluded_items": [k for k in ids if k not in agreed]},
        "invalid_judge_outputs": {"items": sorted(invalid), "kappa_if_counted_as_disagreement": strict},
        "by_class": by_class,
        "supplementary_vs_code_reference": {"note": "planted answer = fail, agent answer checked in code; not the C9 metric",
                                            **{n: cohen_kappa([r[k] for k in ids], [truth[k] for k in ids])
                                               for n, r in {"judge": judge, **humans}.items()}},
        "raters": seal["sheets"],
    }


def cmd_analyse(a: argparse.Namespace) -> None:
    rep = analyse(a.dir)
    if rep["kind"] == "simulated" and not a.out:
        raise SystemExit("simulated run: pass --out outside results/")
    out = a.out or OUT_DIR / f"analysis_seed{rep['seed']}.json"
    cmd = "python -m evaluation.judge_followup analyse --dir evaluation/judge/followup/run"
    _write_new(out, _dump({"command": cmd, **rep}))
    for name, x in [*rep["judge_vs_raters"].items(), ("judge_vs_consensus", rep["judge_vs_consensus"]),
                    ("rater_vs_rater", rep["rater_vs_rater"])]:
        print(f"{name:22} n={x['n']} kappa={x['kappa']} 95% CI {x['kappa_ci95']} agreement={x['agreement']} "
              f"FP={x['false_positives']['n']} FN={x['false_negatives']['n']}")
    print(f"{rep['status']}\n-> {out}")


# ---------------------------------------------------------------- error analysis of the original judge

def diagnose() -> dict:
    """Why the original judge failed answers both r2c raters passed. Reads committed files only."""
    tag = "ollama-qwen2.5-3b_seed43_mixed"
    samples = [json.loads(x) for x in (JUDGE_DIR / f"samples_{tag}.jsonl").read_text(encoding="utf-8").splitlines()]
    verdicts = _load(JUDGE_DIR / f"verdicts_{tag}_v2.json")["verdicts"]
    a, b = (read_labels(JUDGE_DIR / "labels" / f"{tag}_r2c_{w}.csv") for w in "AB")
    rows = []
    for s in samples:
        k, v = s["sample_id"], verdicts[s["sample_id"]]
        if v["verdict"] != "fail" or a[k] != "pass" or b[k] != "pass":
            continue
        shown = any(_in(f, " ".join(s["evidence"])) for f in s["forms"])
        cited = [int(m.group(1)) for c in s["citations"] if (m := re.search(r" p\.(\d+)", c))]
        full = any(_in(f, " ".join(doc_pages(s["doc"]).get(n, "") for n in cited)) for f in s["forms"])
        cause = ("correct_not_found" if s["reference"] == NOT_IN_DOCUMENT else
                 "value_visible_to_judge" if shown else "value_cut_off_at_300_chars")
        rows.append({"id": k, "question": s["question"], "reference": s["reference"], "answer": s["answer"], "cause": cause,
                     "value_on_full_cited_page": full if s["forms"] else None, "judge_reason": v["reason"]})
    natural = [s["sample_id"] for s in samples if s["reference"] == NOT_IN_DOCUMENT and not s["perturbed"]]
    return {"kind": "analysis", "note": "error analysis of M7 round 2 r2c; changes no reported number", "seed": 43,
            "false_negatives": len(rows), "by_cause": dict(Counter(r["cause"] for r in rows)),
            "correct_not_found_answers": {"n": len(natural), "failed_by_judge": sum(verdicts[k]["verdict"] == "fail" for k in natural)},
            "false_positives": sum(verdicts[k]["verdict"] == "pass" and a[k] == b[k] == "fail" for k in verdicts), "items": rows}


def cmd_diagnose(a: argparse.Namespace) -> None:
    rep = diagnose()
    out = a.out or OUT_DIR / "original_judge_errors_seed43_r2c.json"
    _write_new(out, _dump({"command": "python -m evaluation.judge_followup diagnose", **rep}))
    print(f"{rep['false_negatives']} false negatives: {rep['by_cause']} -> {out}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = {"diagnose": cmd_diagnose, "sample": cmd_sample, "seal": cmd_seal, "provenance": cmd_provenance, "judge": cmd_judge, "analyse": cmd_analyse}
    for name in run:
        s = sub.add_parser(name)
        if name in ("diagnose", "analyse"):
            s.add_argument("--out", type=Path)
        if name != "diagnose":
            s.add_argument("--dir", type=Path, required=name in ("sample", "seal", "judge", "provenance"), default=HOME / "run")
        if name in ("sample", "judge"):
            s.add_argument("--fake", action="store_true", help="offline pipeline check, never a result")
        if name == "seal":
            s.add_argument("--labels", type=Path, nargs=2, required=True, help="the two sheets to score")
            s.add_argument("--rejected", type=Path, nargs="*", default=[], help="a sheet an earlier seal attempt rejected")
    a = ap.parse_args(argv)
    run[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
