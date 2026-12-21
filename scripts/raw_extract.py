"""Print a model's raw extraction answer for one DEV document (RCA 0007/0008 diagnostic).

    python -m scripts.raw_extract inv_09.pdf invoice --model ollama/qwen2.5:3b
    python -m scripts.raw_extract grn_09.pdf delivery_receipt --model ollama/qwen2.5:3b

The results rows and spans never keep model text, so "the model left the field out" and "the model named it
differently" look the same there. This sends exactly the prompt extract_fields sends (same system prompt,
prompt version, document text and field outline) once, prints the raw answer, and then what extract_fields
keeps after validation and grounding. Dev documents only: a held-out document is refused. Nothing is written
to results/.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV_DOCS = ROOT / "evaluation" / "dataset" / "dev" / "docs"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("filename", help="a file name under evaluation/dataset/dev/docs, e.g. inv_09.pdf")
    p.add_argument("kind", choices=("invoice", "purchase_order", "delivery_receipt"))
    p.add_argument("--model", required=True)
    p.add_argument("--prompt-version", default="v1")
    a = p.parse_args(argv)
    matches = sorted(DEV_DOCS.rglob(a.filename))
    if not matches:
        raise SystemExit(f"{a.filename} is not a dev document (held-out documents are never used here)")
    os.environ.update({"DATA_DIR": tempfile.mkdtemp(prefix="aidoc_raw_"), "LLM_MODEL": a.model,
                       "PROMPT_VERSION": a.prompt_version})
    from agent import llm, prompts
    from common.config import get_settings
    from common.schemas import DOCUMENT_SCHEMAS, field_outline
    from mcp_server import tools

    s = get_settings()
    dest = s.upload_dir / "diag" / matches[0].name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(matches[0], dest)
    parsed = tools.parse_document({"user_id": "diag", "filename": dest.name})
    if not parsed.ok:
        raise SystemExit(f"parse failed: {parsed.error}")
    doc_id = parsed.data["doc_id"]
    text = tools._dedupe_text(tools._doc_chunks(s, "diag", doc_id))[: s.extract_max_chars]
    messages = [tools._system(), {"role": "user", "content": prompts.render(
        "extract", kind=a.kind.replace("_", " "), fields=field_outline(DOCUMENT_SCHEMAS[a.kind]),
        document=tools._guard_doc(text))}]
    r = llm.complete(messages, "extract")
    print("=== raw model answer ===")
    print(r.text)
    kept = tools.extract_fields({"user_id": "diag", "doc_id": doc_id, "kind": a.kind})
    print("=== extract_fields keeps (a second model call; it may differ) ===")
    print(kept.data if kept.ok else kept.error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
