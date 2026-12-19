"""Dashboards as code: writes the Grafana dashboard JSON files in monitoring/grafana/dashboards/.

    python -m monitoring.build_dashboards          # regenerate (a test fails if the JSON is out of date)

Grafana (grafana/otel-lgtm in compose) provisions every file in that folder at start-up. Metric names are the
Prometheus names of the instruments in common/telemetry.py after OTLP translation (counters get _total).
Every metric panel can be filtered by traffic source (user / simulator / shadow / eval) and model, so
simulated fake-model traffic is never mistaken for real-model results.
"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent / "grafana" / "dashboards"
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
TEMPO = {"type": "tempo", "uid": "tempo"}
F = '{source=~"$source", model=~"$model"}'      # task-level filter
FS = 'source=~"$source", model=~"$model"'       # same, to combine with other matchers


def _target(expr: str, legend: str = "", ref: str = "A", instant: bool = False) -> dict:
    t = {"datasource": PROM, "expr": expr, "legendFormat": legend or "__auto", "refId": ref, "range": not instant}
    if instant:
        t["instant"] = True
    return t


class Board:
    def __init__(self, uid: str, title: str, description: str, tags: list[str], variables: bool = True):
        self.uid, self.title, self.description, self.tags = uid, title, description, tags
        self.panels: list[dict] = []
        self.x = self.y = 0
        self.row_h = 0
        self.variables = variables

    def _place(self, w: int, h: int) -> dict:
        if self.x + w > 24:
            self.x, self.y = 0, self.y + self.row_h
            self.row_h = 0
        pos = {"x": self.x, "y": self.y, "w": w, "h": h}
        self.x += w
        self.row_h = max(self.row_h, h)
        return pos

    def row(self, title: str) -> None:
        if self.x:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        self.panels.append({"type": "row", "title": title, "collapsed": False, "panels": [],
                            "gridPos": {"x": 0, "y": self.y, "w": 24, "h": 1}, "id": len(self.panels) + 1})
        self.y += 1

    def add(self, kind: str, title: str, targets: list[dict], w: int = 8, h: int = 8, unit: str = "short",
            description: str = "", thresholds: list[tuple[float | None, str]] | None = None,
            extra: dict | None = None, datasource: dict = PROM, options: dict | None = None) -> None:
        steps = [{"color": c, "value": v} for v, c in (thresholds or [(None, "green")])]
        panel = {
            "id": len(self.panels) + 1, "type": kind, "title": title, "description": description,
            "datasource": datasource, "gridPos": self._place(w, h), "targets": targets,
            "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}},
                            "overrides": []},
            "options": options or {},
        }
        if kind == "timeseries":
            panel["fieldConfig"]["defaults"]["custom"] = {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 10,
                                                          "showPoints": "never", "spanNulls": True}
            panel["options"] = options or {"legend": {"displayMode": "list", "placement": "bottom"},
                                           "tooltip": {"mode": "multi"}}
        if kind == "stat":
            panel["options"] = options or {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                                           "colorMode": "value", "graphMode": "area", "textMode": "auto"}
        panel.update(extra or {})
        self.panels.append(panel)

    def text(self, content: str, w: int = 24, h: int = 3) -> None:
        self.panels.append({"id": len(self.panels) + 1, "type": "text", "title": "", "gridPos": self._place(w, h),
                            "options": {"mode": "markdown", "content": content}})

    def json(self) -> dict:
        templating = []
        if self.variables:
            for name, label, metric_label, default in (("source", "Traffic source", "source", ["user", "simulator"]),
                                                       ("model", "Model", "model", ["$__all"])):
                templating.append({
                    "name": name, "label": label, "type": "query", "datasource": PROM,
                    "query": {"query": f"label_values(aidoc_tasks_total, {metric_label})", "refId": name},
                    "definition": f"label_values(aidoc_tasks_total, {metric_label})",
                    "includeAll": True, "allValue": ".*", "multi": True, "refresh": 2, "sort": 1,
                    "current": {"selected": True, "text": default, "value": default},
                })
        return {
            "uid": self.uid, "title": self.title, "description": self.description, "tags": ["aidoc", *self.tags],
            "editable": True, "schemaVersion": 39, "version": 1, "refresh": "10s", "timezone": "browser",
            "time": {"from": "now-30m", "to": "now"}, "graphTooltip": 1,
            "templating": {"list": templating}, "annotations": {"list": []}, "panels": self.panels,
            "links": [{"title": "AI Doc dashboards", "type": "dashboards", "tags": ["aidoc"], "asDropdown": True}],
        }


SIM_NOTE = ("**Traffic source** filter: `simulator` sessions come from `make simulate` (dev-case templates with "
            "injected faults). With `LLM_MODEL=fake` (filter **Model** = fake) they test the monitoring pipeline "
            "only and are **not** model-quality results; real-model experiments are in `results/`.")


def overview() -> Board:
    b = Board("aidoc-overview", "AI Doc / Overview", "Requests, outcomes, latency and escalations", ["overview"])
    b.text(SIM_NOTE)
    b.add("stat", "Tasks (range)", [_target(f"sum(increase(aidoc_tasks_total{F}[$__range]))", "tasks", instant=True)],
          w=4, h=5)
    b.add("stat", "Task error rate (5m)", [_target(
        f'sum(rate(aidoc_tasks_total{{{FS}, status=~"failed|guard_stop|crashed"}}[5m])) / sum(rate(aidoc_tasks_total{F}[5m]))',
        "error rate")], w=4, h=5, unit="percentunit", thresholds=[(None, "green"), (0.1, "orange"), (0.25, "red")])
    b.add("stat", "Escalation rate (5m)", [_target(
        f'sum(rate(aidoc_tasks_total{{{FS}, status="escalated"}}[5m])) / sum(rate(aidoc_tasks_total{F}[5m]))',
        "escalation rate")], w=4, h=5, unit="percentunit", thresholds=[(None, "green"), (0.4, "orange")])
    b.add("stat", "p95 task latency (5m)", [_target(
        f"histogram_quantile(0.95, sum by (le) (rate(aidoc_task_latency_seconds_bucket{F}[5m])))", "p95")],
          w=4, h=5, unit="s", thresholds=[(None, "green"), (20, "orange"), (30, "red")])
    b.add("stat", "Online task success (simulator, 15m)", [_target(
        'sum(increase(aidoc_online_checks_total{result="pass", model=~"$model"}[15m])) / '
        'sum(increase(aidoc_online_checks_total{model=~"$model"}[15m]))', "pass rate")],
          w=4, h=5, unit="percentunit", description="Simulator sessions scored against their dev-case ground truth.")
    b.add("stat", "Tokens per task p50 (15m)", [_target(
        f"histogram_quantile(0.5, sum by (le) (rate(aidoc_task_tokens_bucket{F}[15m])))", "p50")], w=4, h=5)
    b.row("Traffic")
    b.add("timeseries", "Tasks per minute by workflow", [_target(
        f"sum by (workflow) (rate(aidoc_tasks_total{F}[$__rate_interval])) * 60", "{{workflow}}")], w=12, unit="short")
    b.add("timeseries", "Tasks per minute by status", [_target(
        f"sum by (status) (rate(aidoc_tasks_total{F}[$__rate_interval])) * 60", "{{status}}")], w=12, unit="short")
    b.add("timeseries", "Task latency p50 / p95 / p99", [
        _target(f"histogram_quantile(0.5, sum by (le) (rate(aidoc_task_latency_seconds_bucket{F}[5m])))", "p50", "A"),
        _target(f"histogram_quantile(0.95, sum by (le) (rate(aidoc_task_latency_seconds_bucket{F}[5m])))", "p95", "B"),
        _target(f"histogram_quantile(0.99, sum by (le) (rate(aidoc_task_latency_seconds_bucket{F}[5m])))", "p99", "C"),
    ], w=12, unit="s")
    b.add("timeseries", "Traffic by source", [_target(
        'sum by (source) (rate(aidoc_tasks_total{model=~"$model"}[$__rate_interval])) * 60', "{{source}}")], w=12)
    b.row("Logs and traces")
    b.add("logs", "Task log (Loki, click a line for its trace)", [{
        "datasource": LOKI, "refId": "A",
        "expr": '{service_name=~"aidoc-.*"} | logger = "aidoc"'}], w=12, h=10, datasource=LOKI,
          options={"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "enableLogDetails": True})
    b.add("table", "Failing traces (Tempo, status = error)", [{
        "datasource": TEMPO, "refId": "A", "queryType": "traceql", "limit": 20, "tableType": "traces",
        "query": '{ name = "agent.task" && status = error }'}], w=12, h=10, datasource=TEMPO)
    return b


def tools() -> Board:
    b = Board("aidoc-tools", "AI Doc / Tools", "MCP tool calls, errors, retries and latency", ["tools"], variables=False)
    b.add("timeseries", "Tool runs per minute by tool (MCP server)", [_target(
        "sum by (tool) (rate(aidoc_tool_calls_total[$__rate_interval])) * 60", "{{tool}}")], w=12)
    b.add("timeseries", "Tool error rate by tool (5m)", [_target(
        'sum by (tool) (rate(aidoc_tool_calls_total{status!="ok"}[5m])) / sum by (tool) (rate(aidoc_tool_calls_total[5m]))',
        "{{tool}}")], w=12, unit="percentunit", thresholds=[(None, "green"), (0.1, "red")],
          description="Alert 'Tool error rate high' fires above 10% overall.")
    b.add("timeseries", "Tool errors by code", [_target(
        'sum by (tool, status) (rate(aidoc_tool_calls_total{status!="ok"}[$__rate_interval])) * 60', "{{tool}} {{status}}")], w=12)
    b.add("timeseries", "Agent-side retries per minute", [_target(
        "sum by (tool) (rate(aidoc_tool_retries_total[$__rate_interval])) * 60", "{{tool}}")], w=12)
    b.add("timeseries", "Tool latency p95 by tool", [_target(
        "histogram_quantile(0.95, sum by (le, tool) (rate(aidoc_tool_latency_seconds_bucket[5m])))", "{{tool}}")],
          w=12, unit="s")
    b.add("timeseries", "Failed after retries (agent side)", [_target(
        'sum by (tool, status) (rate(aidoc_tool_results_total{status!="ok"}[$__rate_interval])) * 60', "{{tool}} {{status}}")], w=12)
    b.add("table", "Recent failing tool spans (Tempo)", [{
        "datasource": TEMPO, "refId": "A", "queryType": "traceql", "limit": 20, "tableType": "spans",
        "query": '{ name =~ "tool\\\\..*" && status = error }'}], w=24, h=9, datasource=TEMPO)
    return b


def llm() -> Board:
    b = Board("aidoc-llm", "AI Doc / LLM cost and latency", "Tokens, cost and latency per model and purpose", ["llm"],
              variables=False)
    b.text("Local Ollama models cost $0, so **cost is reported as tokens and CPU latency** (plan, Step 1). "
           "The `fake` model is the deterministic test stand-in: its latency and tokens are not model results.", h=2)
    b.add("timeseries", "Tokens per minute by model and direction", [_target(
        "sum by (model, direction) (rate(aidoc_llm_tokens_total[$__rate_interval])) * 60", "{{model}} {{direction}}")], w=12)
    b.add("timeseries", "Tokens per task p50 / p95 by model", [
        _target("histogram_quantile(0.5, sum by (le, model) (rate(aidoc_task_tokens_bucket[15m])))", "p50 {{model}}", "A"),
        _target("histogram_quantile(0.95, sum by (le, model) (rate(aidoc_task_tokens_bucket[15m])))", "p95 {{model}}", "B"),
    ], w=12)
    b.add("timeseries", "LLM latency p95 by purpose", [_target(
        "histogram_quantile(0.95, sum by (le, purpose) (rate(aidoc_llm_latency_seconds_bucket[5m])))", "{{purpose}}")],
          w=12, unit="s")
    b.add("timeseries", "LLM calls per minute by purpose", [_target(
        "sum by (purpose) (rate(aidoc_llm_calls_total[$__rate_interval])) * 60", "{{purpose}}")], w=12)
    b.add("timeseries", "LLM errors per minute", [_target(
        'sum by (model, purpose) (rate(aidoc_llm_calls_total{status="error"}[$__rate_interval])) * 60', "{{model}} {{purpose}}")], w=12)
    b.add("timeseries", "LLM failures by kind (recovered by retry or not)", [_target(
        "sum by (kind, recovered) (increase(aidoc_llm_errors_total[5m]))", "{{kind}} recovered={{recovered}}")], w=12,
          description="Infrastructure kinds (timeout, connection, server_error, ...) vs model behaviour (repetition).")
    b.add("stat", "Cost (USD, range)", [_target("sum(increase(aidoc_llm_cost_usd_total[$__range]))", "USD", instant=True)],
          w=12, unit="currencyUSD")
    return b


def security() -> Board:
    b = Board("aidoc-security", "AI Doc / Security and escalations", "Escalations, guard trips and injection attempts",
              ["security"], variables=False)
    b.add("timeseries", "Escalations per minute by reason", [_target(
        "sum by (reason) (rate(aidoc_escalations_total[$__rate_interval])) * 60", "{{reason}}")], w=12)
    b.add("timeseries", "Escalation rate vs 1h baseline", [
        _target('sum(rate(aidoc_tasks_total{status="escalated"}[5m])) / sum(rate(aidoc_tasks_total[5m]))', "current (5m)", "A"),
        _target('sum(rate(aidoc_tasks_total{status="escalated"}[1h] offset 5m)) / sum(rate(aidoc_tasks_total[1h] offset 5m))',
                "baseline (1h before)", "B"),
    ], w=12, unit="percentunit", description="Alert 'Escalation spike' fires when current > 2x baseline.")
    b.add("timeseries", "Guard trips per minute by guard", [_target(
        "sum by (guard) (rate(aidoc_guard_trips_total[$__rate_interval])) * 60", "{{guard}}")], w=12)
    b.add("timeseries", "Prompt-injection text seen (5m increase)", [_target(
        "sum by (source, pattern) (increase(aidoc_injection_flags_total[5m]))", "{{source}} {{pattern}}")], w=12,
          description="Every match; with GUARDS=on (Phase 4) document lines are removed before the prompt and requests are stopped (see guard trips input_document / input_injection). ASR before/after: results/security/.")
    b.add("table", "Escalated tasks (Tempo)", [{
        "datasource": TEMPO, "refId": "A", "queryType": "traceql", "limit": 20, "tableType": "traces",
        "query": '{ name = "agent.task" && span.task.escalated = true }'}], w=12, h=9, datasource=TEMPO)
    b.add("table", "Injection suspected (Tempo)", [{
        "datasource": TEMPO, "refId": "A", "queryType": "traceql", "limit": 20, "tableType": "traces",
        "query": '{ span.security.injection_suspected != nil }'}], w=12, h=9, datasource=TEMPO)
    return b


def experiments() -> Board:
    b = Board("aidoc-experiments", "AI Doc / Experiments (drift, shadow)", "Drift PSI/KS, the shadow prompt rollout and user feedback",
              ["experiments"], variables=False)
    b.text("Values here come from **simulated traffic** (`make simulate`, `make drift`). With the fake model, "
           "drift on request features checks the pipeline, and shadow v1 vs v2 checks the rollout mechanics; "
           "the real-model shadow result is pending the Phase 2 model choice.", h=2)
    b.add("bargauge", "PSI by request feature (> 0.2 = drift)", [_target(
        "max by (feature) (aidoc_drift_psi)", "{{feature}}", instant=True)], w=12,
          thresholds=[(None, "green"), (0.1, "orange"), (0.2, "red")],
          options={"orientation": "horizontal", "displayMode": "gradient",
                   "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}})
    b.add("bargauge", "KS statistic (latency, confidence, tokens)", [_target(
        "max by (feature) (aidoc_drift_ks_stat)", "{{feature}}", instant=True)], w=12,
          options={"orientation": "horizontal", "displayMode": "gradient",
                   "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}})
    b.add("stat", "Shadow: primary pass rate", [_target(
        'sum(increase(aidoc_shadow_runs_total{primary="pass"}[$__range])) / sum(increase(aidoc_shadow_runs_total[$__range]))',
        "primary", instant=True)], w=6, unit="percentunit")
    b.add("stat", "Shadow: shadow pass rate", [_target(
        'sum(increase(aidoc_shadow_runs_total{shadow="pass"}[$__range])) / sum(increase(aidoc_shadow_runs_total[$__range]))',
        "shadow", instant=True)], w=6, unit="percentunit")
    b.add("table", "Shadow outcomes (primary x shadow)", [_target(
        "sum by (primary, shadow, shadow_version, model) (increase(aidoc_shadow_runs_total[$__range]))", "", instant=True)],
          w=12, extra={"transformations": [{"id": "labelsToFields", "options": {}}]})
    b.add("timeseries", "Online checker pass rate by fault (simulator)", [_target(
        'sum by (fault) (rate(aidoc_online_checks_total{result="pass"}[5m])) / sum by (fault) (rate(aidoc_online_checks_total[5m]))',
        "{{fault}}")], w=12, unit="percentunit")
    b.add("timeseries", "User feedback: thumbs-up share by workflow", [_target(
        'sum by (workflow) (increase(aidoc_feedback_total{rating="up"}[1h])) / sum by (workflow) (increase(aidoc_feedback_total[1h]))',
        "{{workflow}}")], w=12, unit="percentunit",
          description="From the Up/Down buttons under every result (common/feedback.py). Thumbs-down become eval candidates "
                      "with make export-feedback.")
    b.add("timeseries", "User feedback per hour", [_target(
        "sum by (rating) (increase(aidoc_feedback_total[1h]))", "{{rating}}")], w=12)
    b.add("timeseries", "Task confidence p50 by source", [_target(
        "histogram_quantile(0.5, sum by (le, source) (rate(aidoc_task_confidence_bucket[10m])))", "{{source}}")], w=12)
    return b


BOARDS = (overview, tools, llm, security, experiments)


def render() -> dict[str, str]:
    return {f"{fn.__name__}.json": json.dumps(fn().json(), indent=2) + "\n" for fn in BOARDS}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (OUT / name).write_text(text)
        print(f"wrote {OUT / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
