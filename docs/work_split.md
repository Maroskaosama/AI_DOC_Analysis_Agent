# Work split: parallel tracks (from Dec 17)

Phase 1 steps 1 (shared contracts) and 2 (MCP tools) are merged into `main`. From here two tracks run in parallel.
This is a deliberate deviation from "start a phase only after the previous gate": the evaluation work does not depend on the unfinished agent workflows.

| Track | Work | Owns these files |
| --- | --- | --- |
| A: agent and UI | Phase 1 steps 3 (agent workflows), 4 (UI), 6 (use case) | `agent/`, `app/`, `docs/use_case.md` |
| B: evaluation | Phase 1 step 5 + Phase 2 evaluation work (below) | `evaluation/`, `results/`, new `tests/test_eval_*.py`, `tests/test_leakage.py`, `tests/test_fuzz.py`, `tests/test_hallucination.py` |

Shared files (`common/`, `mcp_server/`, `document_processing/`, `Makefile`, `requirements*.txt`, CI): tell the other person before editing.

**Frozen contracts** (change only after agreeing, the eval scoring depends on them):
- `FindingType` names in `common/schemas.py` (`unit_price_mismatch`, `quantity_mismatch`, `total_mismatch`, `supplier_mismatch`, `currency_mismatch`, `date_mismatch`, `po_reference_mismatch`, `missing_line`, `extra_line`, `arithmetic_error`, `missing_field`)
- Tool names and input fields in `common/schemas.py` (`*Input` classes)
- The eval case format below

---

## Track B: step by step

### 0. Set up (once)
```bash
git clone https://github.com/Maroskaosama/AI_DOC_Analysis_Agent.git   # or, if you already have it:
cd AI_DOC_Analysis_Agent && git checkout main && git pull
cp .env.example .env
docker compose up -d --build        # first run downloads the models (~4 GB)
```
If pip is very slow during the build:
`docker compose build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple` then `docker compose up -d`.

Check it works:
- http://localhost:8501 — upload a PDF, ask a question, get a cited answer
- `make smoke` — passes
- Tests (no model needed):
  ```bash
  docker compose exec -T -e LLM_MODEL=fake app sh -c "pip install -q --user pytest==9.2.0 pytest-asyncio==1.5.0 && python -m pytest -q"
  ```
  Expect all tests to pass (85 at the time of writing).

### 1. Read first (30 min)
- `CLAUDE.md` — project rules
- `AI Doc capstone plan.md` — the **C9 Validation** section (case format, 60 cases, metrics)
- `common/schemas.py` — `InvoiceSchema`, `POSchema`, `ReceiptSchema`, `Finding`, `FindingType`, the `*Input` tool classes
- `mcp_server/tools.py` — the public tool functions (`parse_document`, `search_document`, `extract_fields`, `calculate_totals`, `compare_documents`, `check_requirements`); each takes a dict and returns a `ToolResult` (`.ok`, `.data`, `.error`)
- `tests/test_business_tools.py` — shows how to make PDFs and call every tool in a test

### 2. Workflow for every task
```bash
git checkout main && git pull
git checkout -b phase-2-<task>            # e.g. phase-2-generator
# ... work, run the tests ...
git add <your files> && git commit -m "..."
git push -u origin phase-2-<task>
gh pr create --base main --fill           # or open the PR on github.com
```
Merge only when CI is green. Never commit `.env`. One PR per task below.

### 3. Task B1: synthetic document generator → `evaluation/generate.py`
- Fixed seed (`--seed 42`), output under `evaluation/dataset/<split>/docs/<set_id>/`
- Makes invoice / PO / delivery receipt / contract sets as **PDF (reportlab), DOCX (python-docx), XLSX (openpyxl)**; all three libraries are already installed
- Line items go in a **table**, including some tables with merged cells (the parser handles them)
- Injects known defects and writes the expected answer next to each set, using the **exact `FindingType` names**: unit price mismatch, quantity off by one, wrong supplier, different currency, missing tax, total that doesn't add up (`arithmetic_error`), missing/extra line, wrong PO reference, date after deadline
- Test: `tests/test_eval_generate.py` — same seed gives the same files; each defect is found by `compare_documents` / `calculate_totals` with the fake model

### 4. Task B2: 30 dev cases → `evaluation/dataset/dev/cases.jsonl`
One JSON object per line:
```json
{"case_id": "DOC_001", "split": "dev", "scenario": "invoice_comparison", "tags": ["normal"],
 "state": {"user_id": "u1", "autonomy_mode": "agent", "documents": ["inv_01.pdf", "po_01.pdf"]},
 "conversation": [{"role": "user", "content": "Does this invoice match the PO?"}],
 "expected_tool_calls": [{"name": "extract_fields", "params": {"doc_id": "inv_01.pdf", "kind": "invoice"}},
                         {"name": "extract_fields", "params": {"doc_id": "po_01.pdf", "kind": "purchase_order"}},
                         {"name": "calculate_totals", "params": {"doc_id": "inv_01.pdf"}},
                         {"name": "compare_documents", "params": {"left_doc_id": "inv_01.pdf", "right_doc_id": "po_01.pdf"}}],
 "expected_result": {"findings": ["unit_price_mismatch"], "fields": {"unit_price": [12.5, 12.0]}},
 "expected_escalation": true}
```
- Use the **real tool parameter names** (`left_doc_id` / `right_doc_id`, `kind`), not the older `left` / `right` from the plan
- `doc_id` holds the **file name**; the runner swaps in the real id after parsing
- Scenarios: `qa`, `invoice_comparison`, `extraction`, `requirement_check`
- At least 20% (6+) tagged `edge` or `adversarial`: missing fields, multi-currency, empty file, answer not in the document, prompt injection inside a document, another user's document

### 5. Task B3: eval runner + `make eval` → `evaluation/run_eval.py`
- `make eval SPLIT=dev MODEL=fake SEED=42` writes `results/<run_id>.json` with git commit, prompt version, model id
- Metrics: tool recall, tool precision (multiset of tool names), parameter accuracy, task success (expected findings present, no extra ones), escalation accuracy, latency
- **For now** (until track A finishes the agent workflows):
  - `qa` cases run through the agent: `agent.graph.run_task(user_id, request, filenames)`
  - other scenarios are scored at **tool level**: call the expected tools directly from `mcp_server.tools` and check `expected_result`
  - When track A lands step 3, switch these to `run_task` too; the tool-call metrics then compare the agent's real calls with `expected_tool_calls`
- Add a `results/baseline.json` from the first good run

### 6. Task B4: recall@k (C6) → `evaluation/recall_at_k.py`
- 30 labelled queries over the generated documents: query → the chunk/page that holds the answer
- Run `search_document` (BM25, `top_k` 1/3/5) and report recall@1/3/5 into `results/recall.json`
- Hybrid (BM25 + vectors) comes later, only if these numbers say it's needed

### 7. Task B5: hallucination, leakage, fuzz tests
- `tests/test_hallucination.py`: questions whose answer is in no document → the answer must say not found, with no citation
- `tests/test_leakage.py`: fails if any held-out document text or question appears in `agent/prompts/` or exemplar files
- `tests/test_fuzz.py`: Hypothesis property tests on every `*Input` schema and tool: random input never crashes, always returns a structured error. Add `hypothesis` to `requirements-dev.txt` (tell track A)
- Malformed and truncated files: `parse_document` returns a clean error

### 8. Task B6: 60 cases with held-out
- Extend to 60: 40 dev + 20 held-out, stratified by scenario and tag (40 normal / 12 edge / 8 adversarial overall)
- Held-out goes in `evaluation/dataset/heldout/` and is **never** used for prompts, exemplars or tuning; nobody looks at held-out failures until the final run

### 9. Task B7: model comparison, part 1 (C2)
- Run extraction on the generated documents with `LLM_MODEL=ollama/qwen2.5:3b` and `LLM_MODEL=ollama/llama3.2:3b`
- Report field accuracy, valid-on-first-try rate, latency per document, tokens → `results/models_extract.json`
- Note: extraction takes ~30–40 s per document on CPU, so run this on a subset first
- Part 2 (full workflows) waits for track A's step 3

---

## Order and sync points
1. B1 generator → B2 30 cases → B3 runner (this also closes Phase 1 step 5)
2. B4 recall@k, B5 tests
3. B6 60 cases, B7 model comparison
4. When track A merges step 3: B3 runner switches to full workflows, then turn on the CI gate (fail if task success or tool recall drops more than 5 points below `results/baseline.json`)
