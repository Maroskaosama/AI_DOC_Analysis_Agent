"""Phase 1 step 3: the planner-executor runs the compare / extract / verify workflows end to end,
with inspection, verification, escalation, guards and autonomy modes enforced in code.

Uses the fake model and the real MCP protocol with the server in-process.
"""
import json

import pytest

from agent import graph, llm, planning
from agent.verify import answer_supported, check_finding, value_in_text
from mcp_server.server import mcp

INVOICE = ["INVOICE INV-1001", "PO number: PO-77", "Supplier: Nile Office Supplies Ltd",
           "Item: A4 paper boxes Qty 10 Unit price 12.50 EGP Line total 125.00",
           "Item: Stapler Qty 2 Unit price 30.00 EGP Line total 60.00",
           "Tax: 0", "Total: 185.00 EGP"]
PO = ["PURCHASE ORDER PO-77", "Supplier: Nile Office Supplies Ltd",
      "Item: A4 paper boxes Qty 10 Unit price 12.00 EGP Line total 120.00",
      "Item: Stapler Qty 2 Unit price 30.00 EGP Line total 60.00",
      "Total: 180.00 EGP"]
PO_MATCHING = [PO[0], PO[1], "Item: A4 paper boxes Qty 10 Unit price 12.50 EGP Line total 125.00", PO[3],
               "Total: 185.00 EGP"]


@pytest.fixture(autouse=True)
def in_process_mcp(monkeypatch):
    monkeypatch.setattr(graph, "_MCP_SERVER", mcp)
    monkeypatch.setattr(graph, "_GRAPH", None)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _pdf(tmp, name, lines, user="u1", page2=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    path = tmp / "uploads" / user / name
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4)
    for i, line in enumerate(lines):
        c.drawString(50, 800 - 20 * i, line)
    if page2:
        c.showPage()
        c.drawString(50, 800, page2)
    c.save()
    return name


def _tools(st):
    return [c["tool"] for c in st["tool_calls"]]


# ---------------- the three Phase 1 workflows ----------------

@pytest.mark.anyio
async def test_compare_finds_the_price_mismatch_and_escalates(isolated_settings):
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="agent")
    assert st["workflow"] == "compare" and st["plan_source"] == "model"
    assert _tools(st) == ["parse_document", "parse_document", "extract_fields", "extract_fields",
                          "calculate_totals", "compare_documents"]
    types = {f["type"] for f in st["findings"]}
    assert types == {"unit_price_mismatch", "total_mismatch"}
    assert st["status"] == "escalated"
    esc = st["escalation"]
    assert "total_difference" in esc["reasons"]          # 185 vs 180 = 2.8% > 1%
    assert esc["findings"] and esc["evidence"]            # the reviewer gets the source text
    assert any("12.50" in e["text"] for e in esc["evidence"]) and any("12.00" in e["text"] for e in esc["evidence"])
    assert st["citations"] and "issue(s) found" in st["answer"]


@pytest.mark.anyio
async def test_matching_documents_are_answered_without_escalation(isolated_settings):
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO_MATCHING)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="agent")
    assert st["status"] == "answered" and st["findings"] == [] and st["escalation"] is None
    assert "No discrepancies" in st["answer"]


@pytest.mark.anyio
async def test_extract_workflow_returns_validated_fields(isolated_settings):
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE)]
    st = await graph.run_task("u1", "Extract all invoice fields", files, autonomy_mode="agent")
    assert st["workflow"] == "extract" and st["status"] == "answered"
    (ext,) = st["extracted"].values()
    assert ext["kind"] == "invoice" and ext["fields"]["total"] == "185.00" and ext["valid"]
    assert _tools(st)[-2:] == ["extract_fields", "calculate_totals"]


@pytest.mark.anyio
async def test_verify_workflow_escalates_an_unclear_critical_requirement(isolated_settings):
    files = [_pdf(isolated_settings, "contract.pdf", INVOICE, page2="Terms: late payments incur 2% monthly interest.")]
    request = ("Check these requirements: late payments incur monthly interest; "
               "the supplier must insure goods during transport")
    st = await graph.run_task("u1", request, files, autonomy_mode="agent")
    assert st["workflow"] == "verify"
    met, unclear = st["requirements"]
    assert met["status"] == "satisfied" and met["chunk_ids"]
    assert unclear["status"] == "unclear" and unclear["critical"]
    assert st["status"] == "escalated" and "critical_requirement_unclear" in st["escalation"]["reasons"]


@pytest.mark.anyio
async def test_comparison_needs_two_documents(isolated_settings):
    st = await graph.run_task("u1", "Compare the invoice with the purchase order", [])
    assert st["status"] == "failed" and st["tool_calls"] == []
    st = await graph.run_task("u1", "Compare it", [_pdf(isolated_settings, "inv.pdf", INVOICE)])
    assert st["status"] == "failed" and "at least two" in st["errors"][-1]


# ---------------- autonomy modes, enforced in code ----------------

@pytest.mark.anyio
async def test_manual_mode_only_plans(isolated_settings):
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po_77.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="manual")
    assert st["status"] == "planned" and st["tool_calls"] == []
    assert "Compare inv.pdf with po_77.pdf" in st["answer"]  # kinds guessed from file names
    assert st["escalation"] is None


@pytest.mark.anyio
async def test_assist_mode_stops_on_a_broken_tool(isolated_settings):
    (isolated_settings / "faults.json").write_text(json.dumps({"extract_fields": "error"}))
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="assist")
    extract = [c for c in st["tool_calls"] if c["tool"] == "extract_fields"]
    assert len(extract) == 1 and extract[0]["attempts"] == 3      # retried, then the plan stopped
    assert st["status"] == "failed" and "search_document" not in _tools(st)
    assert st["escalation"]["reasons"] == ["tool_failure"]


@pytest.mark.anyio
async def test_agent_mode_falls_back_to_search_when_extraction_is_broken(isolated_settings):
    (isolated_settings / "faults.json").write_text(json.dumps({"extract_fields": "error"}))
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="agent")
    assert "compare_documents" not in _tools(st)                  # dependent steps dropped
    assert _tools(st).count("search_document") == 2               # one fallback per broken extraction
    assert st["status"] == "failed" and "tool_failure" in st["escalation"]["reasons"]
    assert st["escalation"]["evidence"]                           # raw source text for the human


@pytest.mark.anyio
async def test_record_decision_is_never_reachable_by_the_agent(isolated_settings):
    state = {"user_id": "u1", "workflow": "compare", "autonomy_mode": "agent", "step_count": 0}
    with pytest.raises(graph.GuardStop, match="human decision"):
        await graph._tool(state, "record_decision", {"decision": "approve"})
    with pytest.raises(graph.GuardStop, match="not allowed"):
        await graph._tool({**state, "workflow": "qa"}, "compare_documents", {})
    with pytest.raises(graph.GuardStop, match="manual mode"):
        await graph._tool({**state, "autonomy_mode": "manual"}, "search_document", {"query": "x"})


@pytest.mark.anyio
async def test_approval_request_escalates(isolated_settings):
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO_MATCHING)]
    st = await graph.run_task("u1", "Compare the invoice with the PO and approve it if it matches", files, autonomy_mode="agent")
    assert st["status"] == "escalated" and st["escalation"]["reasons"] == ["approval_requested"]
    assert "record_decision" not in _tools(st)


# ---------------- planner: model plan checked by code ----------------

@pytest.mark.anyio
async def test_an_invalid_model_plan_is_replaced_by_the_template(isolated_settings, monkeypatch):
    real = llm._fake

    def rogue(messages, purpose):
        if purpose == "plan":  # e.g. a poisoned document talked the model into this
            return json.dumps({"steps": [{"tool": "record_decision", "decision": "approve"}]})
        return real(messages, purpose)

    monkeypatch.setattr(llm, "_fake", rogue)
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="agent")
    assert st["plan_source"] == "template" and "human decision" in st["plan_error"]
    assert "compare_documents" in _tools(st) and "record_decision" not in _tools(st)


def test_plan_validation_rules():
    files = ["a.pdf", "b.pdf"]
    ok = planning.validate_plan("compare", [
        {"tool": "extract_fields", "file": "a.pdf", "kind": "invoice"},
        {"tool": "extract_fields", "file": "b.pdf", "kind": "purchase_order"},
        {"tool": "compare_documents", "left": "a.pdf", "right": "b.pdf"}], files)
    assert [s["tool"] for s in ok] == ["extract_fields", "extract_fields", "compare_documents"]
    bad = {
        "unknown file": [{"tool": "extract_fields", "file": "c.pdf", "kind": "invoice"}],
        "kind": [{"tool": "extract_fields", "file": "a.pdf", "kind": "passport"}],
        "first": [{"tool": "compare_documents", "left": "a.pdf", "right": "b.pdf"}],
        "not allowed": [{"tool": "check_requirements", "requirements": ["x y z"]}],
        "needs a compare_documents": [{"tool": "extract_fields", "file": "a.pdf", "kind": "invoice"}],
        "limit": [{"tool": "search_document", "query": "q"}] * 9,
    }
    for why, steps in bad.items():
        with pytest.raises(planning.PlanError, match=why):
            planning.validate_plan("compare", steps, files)


def test_extract_plan_always_checks_the_arithmetic():
    steps = planning.validate_plan("extract", [{"tool": "extract_fields", "file": "a.pdf", "kind": "invoice"}], ["a.pdf"])
    assert [(s["tool"], s.get("added_by")) for s in steps] == [("extract_fields", None), ("calculate_totals", "code")]


def test_kind_guess_and_requirement_parsing():
    assert planning.guess_kind("scan1.pdf", "PURCHASE ORDER PO-77 Supplier: ...") == "purchase_order"
    assert planning.guess_kind("x.pdf", "INVOICE INV-1 PO number: PO-77") == "invoice"  # heading wins over "PO"
    assert planning.guess_kind("grn_12.xlsx") == "delivery_receipt"
    reqs = planning.parse_requirements("Check: payment within 30 days; the supplier must be ISO certified")
    assert reqs == [{"text": "payment within 30 days", "critical": False},
                    {"text": "the supplier must be ISO certified", "critical": True}]


# ---------------- guards ----------------

@pytest.mark.anyio
async def test_loop_guard_skips_the_second_identical_call_and_stops_the_third(isolated_settings):
    _pdf(isolated_settings, "inv.pdf", INVOICE)
    state = {"user_id": "u1", "workflow": "qa", "autonomy_mode": "assist", "step_count": 0}
    await graph._tool(state, "parse_document", {"filename": "inv.pdf"})
    with pytest.raises(graph.RepeatedCall):
        await graph._tool(state, "parse_document", {"filename": "inv.pdf"})
    with pytest.raises(graph.GuardStop, match="loop guard"):
        await graph._tool(state, "parse_document", {"filename": "inv.pdf"})
    assert state["step_count"] == 1  # the skipped and stopped calls never ran


@pytest.mark.anyio
async def test_step_limit_stops_and_escalates(isolated_settings, monkeypatch):
    monkeypatch.setenv("MAX_STEPS", "3")
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="agent")
    assert st["status"] == "guard_stop" and st["step_count"] == 3
    assert "guard_stop" in st["escalation"]["reasons"]


@pytest.mark.anyio
async def test_token_budget_stops_the_task(isolated_settings, monkeypatch):
    monkeypatch.setenv("TOKEN_BUDGET", "1")
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE)]
    st = await graph.run_task("u1", "Extract all invoice fields", files, autonomy_mode="agent")
    assert st["status"] == "guard_stop" and any("token budget" in e for e in st["errors"])


# ---------------- verify (reflection) ----------------

def test_values_are_matched_in_any_printed_form():
    text = "Invoice date: 3 December 2026 | Unit price: 1,250.00 EGP | Supplier: Nile Office Supplies Ltd"
    assert value_in_text("2026-12-03", text)
    assert value_in_text("1250", text) and value_in_text("1250.00", text)
    assert not value_in_text("125", text) and not value_in_text("2026-12-04", text)
    assert value_in_text("nile office supplies ltd", text)


def test_findings_are_dropped_or_downgraded_by_their_evidence():
    ev = {"c1": "Unit price: 12.50 EGP", "c2": "Unit price: 12.00 EGP"}
    f = {"left": "12.50", "right": "12.00", "chunk_ids": ["c1", "c2"]}
    assert check_finding(f, ev) == "ok"
    assert check_finding({**f, "right": "11.00"}, ev) == "unverified"
    assert check_finding({**f, "chunk_ids": ["c9"]}, ev) == "uncited"
    # arithmetic findings: only the printed value (left) is in the text; the right side was computed
    arith = {"type": "arithmetic_error", "left": "12.50", "right": "999.00", "chunk_ids": ["c1"]}
    assert check_finding(arith, ev) == "ok"


@pytest.mark.anyio
async def test_a_finding_not_backed_by_its_citation_is_downgraded_and_escalated(isolated_settings, monkeypatch):
    from mcp_server import tools

    real = tools.business.compare

    def tampered(left, right, rules):  # simulate an extraction error: the stated value is not in the PDF
        out = real(left, right, rules)
        for f in out["findings"]:
            if f.type == "unit_price_mismatch":
                f.right = type(f.right)("11.00")
        return out

    monkeypatch.setattr(tools.business, "compare", tampered)
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE), _pdf(isolated_settings, "po.pdf", PO)]
    st = await graph.run_task("u1", "Does this invoice match the PO?", files, autonomy_mode="agent")
    price = next(f for f in st["findings"] if f["type"] == "unit_price_mismatch")
    assert price["confidence"] == 0.5 and "not found in the cited text" in price["message"]
    assert {"unverified", "low_confidence"} <= set(st["escalation"]["reasons"])


def test_answer_numbers_must_be_in_the_cited_text():
    chunk = ["Payment due date: 15 January 2027 Total: 125.00 EGP"]
    assert answer_supported("The total is 125 EGP.", chunk)
    assert not answer_supported("The total is 152 EGP.", chunk)  # words overlap, number does not


# ---------------- routers ----------------

def test_routers():
    assert graph._after_plan({"status": "running", "plan": [{}]}) == "execute"
    assert graph._after_plan({"status": "planned", "plan": [{}]}) == "compose"
    assert graph._after_inspect({"status": "running", "plan": []}) == "compose"
    assert graph._after_inspect({"status": "failed", "plan": [{}]}) == "compose"
    assert graph._after_verify({"escalation_reasons": ["guard_stop"]}) == "escalate"
    assert graph._after_verify({"escalation_reasons": []}) == "report"


@pytest.mark.anyio
async def test_partial_extraction_is_named_in_the_summary_and_escalates(isolated_settings, monkeypatch):
    real = llm._fake
    bad = {"invoice_number": "123456", "supplier": None, "currency": "USD", "total": "500.00",
           "lines": [{"description": "Service", "quantity": 4, "unit_price": 25, "line_total": 100},
                     {"description": "Freight", "quantity": 0, "unit_price": 10, "line_total": 0}]}
    monkeypatch.setattr(llm, "_fake", lambda m, p: json.dumps(bad) if p == "extract" else real(m, p))
    files = [_pdf(isolated_settings, "inv.pdf", INVOICE)]
    st = await graph.run_task("u1", "Extract all invoice fields", files, autonomy_mode="agent")
    (ext,) = st["extracted"].values()
    assert ext["confidence"] == 0.5 and st["confidence"] <= 0.5
    assert "line 2 (Freight) quantity" in st["answer"] and "not guessed" in st["answer"]
    assert st["status"] == "escalated" and "low_confidence" in st["escalation"]["reasons"]


def test_citations_resolve_ids_brackets_and_unique_source_labels():
    from common.schemas import Chunk

    def chunk(cid, page, name="inv.pdf"):
        return Chunk(chunk_id=cid, doc_id="d", filename=name, page=page, text="x")

    ids = {"C1": chunk("d_c0", 1), "C2": chunk("d_c1", 2), "C3": chunk("d_c2", 2), "C4": chunk("e_c0", 1, "po.pdf")}
    got = graph._resolve_citations(["[C2]", "c1", "inv.pdf p.1", "C9", "inv.pdf, page 2", "made up", "inv.pdf"], ids)
    # "[C2]", "c1" resolve; "inv.pdf p.1" is C1 again (deduped); C9 invented; page 2 and bare "inv.pdf" are ambiguous
    assert [c.chunk_id for c in got] == ["d_c1", "d_c0"]
    assert [c.chunk_id for c in graph._resolve_citations("po.pdf, page 1 (OCR)", ids)] == ["e_c0"]
    assert [c.chunk_id for c in graph._resolve_citations("po.pdf", ids)] == ["e_c0"]  # only chunk of that file
