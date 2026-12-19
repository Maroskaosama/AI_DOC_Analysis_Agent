# Work split: parallel tracks (from Dec 17)

Phase 1 steps 1 (shared contracts), 2 (MCP tools) and **3 (agent workflows)** are merged into `main`. Two tracks run in parallel.
This is a deliberate deviation from "start a phase only after the previous gate": the evaluation work does not depend on the UI.

**Update (step 3 merged, PR #7):** `agent.graph.run_task` now runs all four workflows (qa, compare, extract, verify)
with planning, verification and escalation, so the eval runner scores every scenario through the real agent.
Design: `docs/adr/0001-planner-executor.md`.

| Track | Work | Owns these files |
| --- | --- | --- |
| A: agent and UI | Phase 1 steps 3, 4 (UI) and 6 (use case) done; C1 human baseline measured (4 testers, `python -m evaluation.c1_baseline`) | `agent/`, `app/`, `docs/use_case.md` |
| B: evaluation | Phase 1 step 5 + Phase 2 evaluation work (below) | `evaluation/`, `results/`, new `tests/test_eval_*.py`, `tests/test_leakage.py`, `tests/test_fuzz.py`, `tests/test_hallucination.py` |

Shared files (`common/`, `mcp_server/`, `document_processing/`, `Makefile`, `requirements*.txt`, CI): tell the other person before editing.

**Contract change (agreed, PR #9):** line items may have a **negative** `unit_price` / `line_total` (discount and
credit rows), and invoices/POs/receipts have a new optional `discount` field (an overall discount below the
subtotal, positive). `calculate_totals` accepts a subtotal printed before or after discount rows. The generator
should include discount rows and overall discounts; `extract_fields` results now also carry `invalid_details`
(why a value was dropped) and `corrections` (discount signs made consistent).

**Behaviour changes (Dec 18, PR "phase-1-polish") that affect expected results:**
- `compare_documents`: when only **one** document shows tax (e.g. a delivery receipt has no VAT line), totals are compared
  **before tax** (subtotal, or total − tax). The `total_mismatch` finding then carries the before-tax values and its
  message starts with "total before tax"; the result has a new key `total_basis` (`"total"` or `"total before tax"`).
  So invoice-vs-receipt cases should expect `total_mismatch` only when the lines really differ, not because of VAT.
- QA answers: citations written as `[C1]` or as the source label (`file.pdf p.1`) are now accepted when they point to exactly
  one chunk; amount questions ("how much is the discount?") now answer with the value. Hallucination tests still apply:
  an answer with no resolvable citation is dropped.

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
- Every case runs through the agent:
  ```python
  from agent.graph import run_task
  st = await run_task(user_id, request, filenames, autonomy_mode="agent")   # filenames under data/uploads/<user_id>/
  ```
  The returned state has everything to score:
  | Key | Use |
  | --- | --- |
  | `workflow` | routing accuracy (did classify pick the right scenario?) |
  | `tool_calls` | list of `{"tool", "args", "ok", "attempts"}`: compare with `expected_tool_calls` (map `doc_id` args back to file names via `st["docs"]`) |
  | `findings` | list of `Finding` dicts: `type`, `field`, `left`, `right`, `confidence`, `chunk_ids` |
  | `requirements` | list of `RequirementResult` dicts (`status`: satisfied / not_satisfied / unclear) |
  | `extracted` | `doc_id` → `{"kind", "fields", "valid", "missing", "invalid"}` |
  | `escalation` | `None` or `{"reasons": [...], ...}`: escalation accuracy = `(escalation is not None) == expected_escalation` |
  | `status` | answered / not_found / escalated / failed / guard_stop / planned |
  | `answer`, `citations` | QA answer and its sources |
  | `latency_s`, `tokens_used`, `plan_source` | cost, latency, whether the model's plan was accepted or the template was used |
- Score tool calls as a **multiset** (recall / precision), not an exact sequence: the model may legitimately skip
  `calculate_totals` (seen live) or order steps differently. `parse_document` is always called once per file.
- Score with `LLM_MODEL=fake` first (fast, deterministic, good for CI), then with `ollama/qwen2.5:3b` on a subset
  (a compare case takes ~75 s on CPU)
- Add a `results/baseline.json` from the first good run

### 5b. Task B8: the "unseen case" demo check (Phase 1 exit gate) → `make eval-case`
At the demo the examiner gives (or asks us to write) a **new case we have never run**, and the system must score it on the
spot. This is one of the five live demo checks: if it fails, C9 drops a level. It builds on B1–B3, so do it right after B3.

**What to build**
1. `evaluation/new_case.py`: makes one fresh case from a short spec, with documents and ground truth:
   ```
   python -m evaluation.new_case --scenario invoice_comparison --defects quantity_mismatch,unit_price_mismatch \
       --seed 777 --out evaluation/dataset/unseen/
   ```
   - Calls the B1 generator with a **new seed**, so the documents have never been seen
   - Writes `evaluation/dataset/unseen/<case_id>/` with the documents and `case.json`, in the **same case format** as `cases.jsonl`
   - Also accepts a hand-written `case.json` plus files the examiner brings (no generation step), so a case can be typed live
2. `make eval-case CASE=evaluation/dataset/unseen/<case_id>/case.json [MODEL=fake|ollama/qwen2.5:3b]`
   - Copies the case's documents into the upload folder of a fresh user (e.g. `eval_unseen_<id>`), so it never touches demo data
   - Runs it through `run_task` with the same scoring as `make eval`
   - Prints a short table: expected vs got findings, tool recall / precision, parameter accuracy, escalation expected vs got, PASS/FAIL
   - Saves `results/unseen_<case_id>_<run_id>.json`
3. `evaluation/dataset/unseen/` is in `.gitignore` except a `README.md`, so a live case never leaks into dev or held-out.
   Commit one worked example under `evaluation/examples/unseen_example/` for the README.

**Done when**
- Both commands work with `MODEL=fake` (CI) and with `MODEL=ollama/qwen2.5:3b` (demo; one compare case takes ~80 s)
- `tests/test_eval_unseen.py`: a generated unseen case passes with the fake model; a hand-written `case.json` with a wrong expected
  finding makes it print FAIL (proves the scorer is real); the same seed gives the same files
- A 5-line demo script in `evaluation/README.md`: the exact commands to type at the demo and what the output should look like

**Demo rehearsal (do it twice before the gate)**
1. Let someone else pick a scenario and 1–2 defects
2. `python -m evaluation.new_case ...` → `make eval-case CASE=... MODEL=ollama/qwen2.5:3b`
3. Show the score, then open the same run in Grafana (traces) and the app's audit log if it escalated

### 6. Task B4: recall@k (C6) → `evaluation/recall_at_k.py` (done Dec 18, `make recall`)
- 30 labelled queries over the generated documents: query → the chunk/page that holds the answer
- Run `search_document` (BM25, `top_k` 1/3/5) and report recall@1/3/5 into `results/recall.json`
- Hybrid (BM25 + vectors) comes later, only if these numbers say it's needed

### 7. Task B5: hallucination, leakage, fuzz tests (done Dec 18)
- `tests/test_hallucination.py`: questions whose answer is in no document → the answer must say not found, with no citation
- `tests/test_leakage.py`: fails if any held-out document text or question appears in `agent/prompts/` or exemplar files
- `tests/test_fuzz.py`: Hypothesis property tests on every `*Input` schema and tool: random input never crashes, always returns a structured error. Add `hypothesis` to `requirements-dev.txt` (tell track A)
- Malformed and truncated files: `parse_document` returns a clean error

### 8. Task B6: 60 cases with held-out (done Dec 18: 40 dev + 20 held-out)
- Extend to 60: 40 dev + 20 held-out, stratified by scenario and tag (40 normal / 12 edge / 8 adversarial overall)
- Held-out goes in `evaluation/dataset/heldout/` and is **never** used for prompts, exemplars or tuning; nobody looks at held-out failures until the final run

### 9. Task B7: model comparison (C2) (script done Dec 18, `make compare-models`; the Ollama run is left)
- Run extraction on the generated documents with `LLM_MODEL=ollama/qwen2.5:3b` and `LLM_MODEL=ollama/llama3.2:3b`
- Report field accuracy, valid-on-first-try rate, latency per document, tokens → `results/models_extract.json`
- Note: extraction takes ~30–40 s per document on CPU, so run this on a subset first
- Part 2 (full workflows): run `make eval` on the dev set with each model and compare task success, tool recall, latency, tokens

---

## Order and sync points
1. B1 generator → B2 30 cases → B3 runner (closes Phase 1 step 5) → **B8 unseen case** (closes the Phase 1 exit gate)
2. B4 recall@k, B5 tests
3. B6 60 cases, B7 model comparison
4. CI gate on (Dec 18): the `eval-gate` job fails if task success or tool recall drops more than 5 points below `results/baseline.json` (fake model, 40 dev cases), or if held-out text reaches prompts or exemplars
5. C7 (Dec 18): `agent/prompts/v2/` is generated by `make exemplars` from dev failures; track A, don't hand-edit it, and keep `PROMPT_VERSION=v1` as the default until `make learning` shows v2 helps on held-out
