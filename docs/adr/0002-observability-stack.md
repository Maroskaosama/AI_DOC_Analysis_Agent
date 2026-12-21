# ADR 0002: Observability with OpenTelemetry into grafana/otel-lgtm

Status: accepted (Phase 3, Dec 18 2026). Rubric C10 (L10 Monitoring).

## Context
C10 asks for spans per node, tool and LLM call (tokens, latency, version) into Grafana + Tempo/Loki/Prometheus
or a justified Langfuse/Phoenix setup, dashboards as code, 3+ alerts shown firing, drift (PSI/KS), a shadow or
canary rollout, failing traces exported to evals and PII redaction. The must-have list adds a traffic
simulator with 300+ sessions and faults feeding the live stack. Two students, seven days, a laptop.

## Decision
1. **One container**: `grafana/otel-lgtm` (OTel collector, Prometheus, Tempo, Loki, Grafana). Rejected
   Langfuse/Phoenix: they cover LLM traces well but not Prometheus alerting or logs, so we would still need
   Grafana; one image keeps `docker compose up` simple and the demo cannot lose a service.
2. **OpenTelemetry SDK in-process** (`common/telemetry.py`), OTLP over HTTP. Spans:
   `agent.task` > `node.<name>` > `mcp.call_tool` > `tool.<name>` (MCP propagates the trace context in
   `_meta`, so agent and tool-server spans form one trace) and `llm.call` with `gen_ai.*` token attributes,
   `llm.latency_ms`, `prompt.version`, `app.version`. Session attributes (`session.id`, `user_id_hash`,
   `workflow`, `traffic.source`) are copied from a task context onto every span. Failures set span status
   ERROR, so TraceQL `{status = error}` finds failing traces.
3. **Metrics** are OTel instruments named `aidoc_*` (Prometheus adds `_total` / `_bucket`). Counters carry no
   unit (a unit would be appended to the Prometheus name). Every task metric has `source` (user, simulator,
   shadow, eval) and `model` labels, so **simulated fake-model traffic can never be read as a real-model
   result**: dashboards filter on both.
4. **Logs** go through a small OTel logging handler (the SDK no longer ships one), emitted in the current
   context so each Loki line carries its trace id.
5. **PII redaction at two layers**: on set (span processor wraps `set_attribute` / `add_event`; a logging
   filter redacts messages) and on export (a span exporter wrapper and a log exporter wrapper redact name,
   attributes, events, status and bodies). The second layer catches attributes passed at span creation and
   exception events, which the first cannot see. Tests push PII through a full agent run and through logs.
6. **Dashboards and alerts as code**: `monitoring/build_dashboards.py` generates the five dashboard JSON files
   (a test fails if they are stale or query a metric the code does not emit); alert rules are provisioned
   YAML. Each alert names the simulator scenario that fires it.
7. **Injection monitoring is detection only** in Phase 3 (`common/injection.py`): it counts, it does not
   block. Blocking guards and the measured attack success rate belong to Phase 4 (C12), so the before/after
   comparison stays honest.

## Consequences
- The simulator, eval runs and the app share one metrics schema; the `source` label separates them.
- Tool faults for simulated users are per user (`faults.json` `users` key), so a simulator run against the
  live stack does not break tools for real users.
- Shadow runs use a per-task prompt override (`common.config.prompt_version_override`), not a second process.
- The fake model's latency and tokens are not model results; real-model monitoring numbers wait for the
  Phase 2 model choice.
