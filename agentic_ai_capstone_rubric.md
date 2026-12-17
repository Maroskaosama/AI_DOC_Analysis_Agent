# Agentic AI Capstone: Evaluation Criteria and Rubric

## Overview & Grading Policy
Each team picks its own use case and is graded out of **100 points** based on **runnable, testable evidence**—not on claims in the report.

- **Scoring Scale (0–4 per criterion):**
  - **4** — Exemplary
  - **3** — Proficient
  - **2** — Developing
  - **1** — Beginning
  - **0** — Missing
- **Point Calculation:**
  $$\text{Points} = \text{Weight} \times \frac{\text{Level}}{4}$$

---

## Evaluation Rubric

| Criterion (Lecture) | Pts | Full Marks Require |
| :--- | :---: | :--- |
| **C1: Use Case** (L01) | 5 | Baseline quantified; justification for why an agent is needed instead of a fixed workflow; 3–5 key scenarios with numeric targets. |
| **C2: Design** (L02) | 7 | Architecture + decision records; 2+ models compared on own evals for quality, latency, and cost per task. |
| **C3: UX** (L03) | 5 | User controls autonomy; confidence shown; graceful failure; tested with 5+ users. |
| **C4: Tools** (L04) | 7 | Typed, validated tools with structured errors, timeouts, and retries; 1+ MCP server. |
| **C5: Orchestration** (L05) | 7 | Pattern and tool selection justified; context budget; step limits and loop guards. |
| **C6: Memory** (L06) | 7 | Retrieval choice measured ($\text{recall}@k$ on 30+ queries); write and expiry policy; cited sources. |
| **C7: Learning** (L07) | 5 | Exemplars, Reflexion, or fine-tuning, with before/after results on held-out data. |
| **C8: Multi-Agent** (L08) | 6 | Agent count justified (single vs. multi-agent ablation for top marks); persistent shared state. |
| **C9: Validation** (L09) | 15 | 50+ structured cases (state, conversation, expected tool calls + params), 20% edge/adversarial, held-out split; tool recall, precision, and parameter accuracy; 5+ runs per case; hallucination and fuzz tests; LLM judge checked against human labels ($\kappa \ge 0.6$); evals in CI block regressions. |
| **C10: Monitoring** (L10) | 12 | OpenTelemetry spans per node, tool, and LLM call (tokens, latency, version) into Grafana + Tempo/Loki/Prometheus, or a justified Langfuse/Phoenix setup; dashboards as code; 3+ alerts shown firing; a drift test (PSI or KS); shadow or canary rollout; failing traces exported to evals; PII redacted. |
| **C11: Improvement** (L11) | 8 | 3+ root-cause analyses; versioned prompts with before/after evals; one A/B, bandit, or shadow experiment. |
| **C12: Security** (L12) | 10 | MAESTRO threat model; red teaming (Garak, PyRIT, or DeepTeam) with attack success rate before/after; input/output guards, least-privilege tools, sandboxing; per-user memory isolation. |
| **C13: Human-Agent** (L13) | 6 | Approval gate on every irreversible action; escalation thresholds with context; audit log. |
| **Total** | **100** | |

---

## Must-Haves (Hard Requirements)
> **Warning:** Missing any of the following caps the total project score at **50/100**.

- One-command startup via `docker compose up`.
- Evaluation set committed in the repository.
- A traffic simulator (300+ sessions with injected faults) feeding a live monitoring stack.
- No secrets committed in Git.

---

## Live Demo Checks
During the demo, the evaluator will actively test the system by performing the following actions:
1. Adding an unseen test case.
2. Breaking a tool.
3. Planting a poisoned document.
4. Triggering an escalation.
5. Asking the team to reproduce any reported number.

*Note: Each failed check drops the related criterion by **one level**.*

---

## Score Caps
Specific failures impose strict upper limits on individual criteria:

- **Unreproducible numbers:** Caps **C9 (Validation)** at Level 2.
- **Test cases leaked into prompts:** Caps **C9 (Validation)** at Level 2.
- **Monitoring stack not running at demo:** Caps **C10 (Monitoring)** at Level 1.
- **Secret found in Git history:** Caps **C12 (Security)** at Level 1.

---

## Written Exam
You will have a **written exam** answering questions specifically about your project. Please prepare accordingly.