# ADR 0001: Planner-executor with inspection, verification and escalation

Status: accepted (Phase 1, Dec 17 2026). Rubric C5 (Ch 5), C13 (Ch 13).

## Context
The agent runs four workflows: question answering, invoice vs PO/receipt comparison, field extraction
and requirement checks. The model is a 3B model (qwen2.5:3b) on a CPU: about 30 s per call. Results
are financial and must be checkable, so every claim needs a citation and a human decides anything
irreversible.

## Decision
A **planner-executor** in LangGraph, with **hierarchical tool selection**:

```
classify -> ingest -> plan -> execute <-> inspect -> compose -> verify -> [escalate] -> report
```

1. `classify` picks the workflow; each workflow has a tool allowlist (`agent/planning.py`).
2. `ingest` reads every upload with `parse_document`, so the planner sees each document's first lines.
3. `plan`: the model writes the steps (at most 8) from the allowlist only. **Code validates the plan**
   (allowed tools, known files, extract before compare, required step present). A broken plan is
   replaced by a deterministic template plan and the reason is recorded (`plan_source`, `plan_error`).
4. `execute` runs one tool call per step through one guarded function (`_tool`).
5. `inspect` absorbs each result; on a failure or empty result it drops dependent steps and adds a
   fallback tool (Agent mode) or stops (Assist mode).
6. `verify` (reflection): each finding's values must appear in its cited text; uncited findings are
   dropped, unverified ones are downgraded to confidence 0.5. QA answers: every number must be in the
   cited text.
7. `escalate` hands off with reasons, findings, verdicts and source text when confidence < 0.7, totals
   differ by > 1%, the supplier differs, a critical requirement is unclear, a tool failed, a guard
   fired, or the user asked for an approval.

Numbers never pass through the model between steps: tools read the saved, validated extractions by
`doc_id`, and business rules (totals, tolerances) are plain Python.

## Alternatives considered
| Pattern | Why not |
| --- | --- |
| ReAct (reason-act loop) | One model call per step: ~6 extra calls (~3 min on CPU) for a comparison. A 3B model in a long loop repeats calls and loses track. Step-by-step choices are hard to score against `expected_tool_calls`. A poisoned document read mid-loop can steer the next action. |
| Fixed workflow (no model planning) | Cheapest and most reliable, but cannot adapt to unusual document sets; it is the **fallback** here, not the main path. |
| Multi-agent (supervisor + workers) | Coordination overhead and more failure points for four short workflows; planned only as an ablation (Phase 2). |

## Consequences
- Predictable cost: one planning call, then tools; the model is called again only to extract fields,
  check requirements, rewrite an empty search or write a QA answer.
- Testable: the plan is a list compared directly with `expected_tool_calls` (tool recall, precision,
  parameter accuracy).
- Safer: the allowlist and validation run before anything executes; `record_decision` is in no
  allowlist and `_tool` refuses it, so only a human (approval token from the UI) can record a decision.
- Less flexible for open-ended requests: unclear requests fall back to QA (classifier confidence < 0.7)
  and failures escalate instead of improvising.

## Guards (all in code, each with a test in `tests/test_workflows.py`)
| Guard | Behaviour |
| --- | --- |
| Step limit (`MAX_STEPS`, 10) | Stop, status `guard_stop`, escalate |
| Token budget (`TOKEN_BUDGET`) | Stop before the next model or tool call, escalate |
| Loop guard | 2nd identical call: skipped, plan continues; 3rd: stop, escalate |
| Tool allowlist | A tool outside the workflow or the mode is refused |
| Human-only tools | `record_decision` refused for the agent in every mode |

## Autonomy modes (enforced in `_tool` and `inspect`, not in prompts)
| Mode | Runs tools | Recovers on its own | Records decisions |
| --- | --- | --- | --- |
| Manual | No: shows the plan | No | No |
| Assist | Yes | No: stops at the first failure | No |
| Agent | Yes | Yes: replans, fallback search, query rewrite | No (human approval only) |

Note: the earlier plan text described Assist as "read-only tools". Every analysis tool is read-only
with respect to business records (only `record_decision` writes one), so that wording would not
separate Assist from Agent; the difference is self-recovery.
