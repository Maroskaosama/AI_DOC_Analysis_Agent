"""OpenTelemetry setup: traces to Tempo, metrics to Prometheus, logs to Loki (all through grafana/otel-lgtm).

If OTEL_EXPORTER_OTLP_ENDPOINT is unset (unit tests, CI), nothing is exported: the instruments below
are no-ops until a provider is installed (tests install in-memory ones).

Span names (AI Doc capstone plan.md, Monitoring design):
    agent.task            one per request (session.id, user_id_hash, workflow, task.status, traffic.source)
    node.<name>           one per LangGraph node
    mcp.call_tool         one per attempt from the agent (tool.name, tool.attempt, tool.ok)
    tool.<name>           one per tool run inside the MCP server (tool.status, tool.latency_ms)
    llm.call              one per model call (gen_ai.request.model, gen_ai.usage.*, llm.latency_ms, prompt.version)
Every span carries app.version and prompt.version, and inside a task also session.id, user_id_hash,
traffic.source and workflow (from the task context below).

PII: every string leaving the process (span names, attributes, events, status messages, log bodies and
log attributes) goes through common.redaction.redact, at two layers: when it is set (RedactingSpanProcessor,
RedactingLogFilter) and again at export (RedactingSpanExporter, RedactingLogExporter).
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import os
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

from opentelemetry import metrics, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status, StatusCode

from common.config import effective_prompt_version, get_settings
from common.redaction import redact

_initialised = False
LOG = logging.getLogger("aidoc")


# ---------------------------------------------------------------- PII redaction

def _redact_value(v: Any) -> Any:
    if isinstance(v, str):
        return redact(v)
    if isinstance(v, (list, tuple)):
        return type(v)(redact(x) if isinstance(x, str) else x for x in v)
    return v


def _redact_attrs(attrs: Any) -> dict:
    return {k: _redact_value(v) for k, v in (attrs or {}).items()}


class RedactingSpanProcessor(SpanProcessor):
    """First layer: masks PII when attributes and events are set. Attributes become immutable when a
    span ends, so set_attribute, set_attributes and add_event are wrapped on every new span."""

    def on_start(self, span, parent_context=None) -> None:  # type: ignore[override]
        set_attribute, set_attributes, add_event = span.set_attribute, span.set_attributes, span.add_event

        def _set_attribute(key, value):
            return set_attribute(key, _redact_value(value))

        def _set_attributes(attributes):
            return set_attributes(_redact_attrs(attributes))

        def _add_event(name, attributes=None, timestamp=None):
            return add_event(redact(name), _redact_attrs(attributes), timestamp)

        span.set_attribute = _set_attribute  # type: ignore[method-assign]
        span.set_attributes = _set_attributes  # type: ignore[method-assign]
        span.add_event = _add_event  # type: ignore[method-assign]


def redact_span(sp: ReadableSpan) -> ReadableSpan:
    """A copy of a finished span with PII masked in its name, attributes, events and status message.
    Catches what the processor cannot: attributes passed at span creation and exception events."""
    status = sp.status
    if status.description:
        status = Status(status.status_code, redact(status.description))
    return ReadableSpan(
        name=redact(sp.name), context=sp.context, parent=sp.parent, resource=sp.resource,
        attributes=_redact_attrs(sp.attributes),
        events=[Event(redact(e.name), _redact_attrs(e.attributes), e.timestamp) for e in sp.events],
        links=sp.links, kind=sp.kind, status=status, start_time=sp.start_time, end_time=sp.end_time,
        instrumentation_scope=sp.instrumentation_scope,
    )


class RedactingSpanExporter(SpanExporter):
    """Second layer: redacts every span again just before it leaves the process."""

    def __init__(self, inner: SpanExporter):
        self.inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self.inner.export([redact_span(s) for s in spans])

    def shutdown(self, *args, **kwargs) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self.inner.force_flush(timeout_millis)


class RedactingLogFilter(logging.Filter):
    """Masks PII in a log record's formatted message before any handler sees it."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


class OTelLogHandler(logging.Handler):
    """Python logging -> OTel logs (Loki). Emitted in the current context, so each log line carries the
    trace and span id and Grafana links it to its trace. Extra fields (logger.info(..., extra={...}))
    whose names start with 'aidoc_' become log attributes."""

    _LEVELS = {logging.DEBUG: 5, logging.INFO: 9, logging.WARNING: 13, logging.ERROR: 17, logging.CRITICAL: 21}

    def __init__(self, provider) -> None:
        super().__init__()
        self._logger = provider.get_logger("aidoc")
        self.addFilter(RedactingLogFilter())

    def emit(self, record: logging.LogRecord) -> None:
        from opentelemetry.logs import SeverityNumber

        try:
            attrs = {k[len("aidoc_"):]: _redact_value(v) for k, v in record.__dict__.items()
                     if k.startswith("aidoc_") and isinstance(v, (str, int, float, bool))}
            attrs["logger"] = record.name
            self._logger.emit(body=redact(record.getMessage()), severity_text=record.levelname,
                              severity_number=SeverityNumber(self._LEVELS.get(record.levelno, 9)), attributes=attrs)
        except Exception:  # logging must never break a request
            self.handleError(record)


def _log_exporter(inner):
    """Wraps an OTel log exporter so bodies and attributes are redacted at export too."""
    from opentelemetry.sdk.logs.export import LogRecordExporter

    class RedactingLogExporter(LogRecordExporter):
        def export(self, batch):
            for rec in batch:
                lr = rec.log_record
                if isinstance(lr.body, str):
                    lr.body = redact(lr.body)
                if lr.attributes:
                    lr.attributes = _redact_attrs(lr.attributes)
            return inner.export(batch)

        def shutdown(self, *args, **kwargs):
            inner.shutdown()

        def force_flush(self, timeout_millis: int = 30_000) -> bool:
            return inner.force_flush(timeout_millis)

    return RedactingLogExporter()


def install_log_handler(provider) -> OTelLogHandler:
    handler = OTelLogHandler(provider)
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    return handler


# ---------------------------------------------------------------- setup

def setup_telemetry(service_name: str) -> None:
    global _initialised
    if _initialised:
        return
    _initialised = True
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return
    from opentelemetry.logs import set_logger_provider
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

    s = get_settings()
    resource = Resource.create({
        "service.name": os.getenv("OTEL_SERVICE_NAME", service_name), "service.version": s.app_version,
        "deployment.environment": os.getenv("APP_ENV", "dev"),
    })
    tp = TracerProvider(resource=resource)
    tp.add_span_processor(RedactingSpanProcessor())
    tp.add_span_processor(BatchSpanProcessor(RedactingSpanExporter(OTLPSpanExporter())))
    trace.set_tracer_provider(tp)
    interval = int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "10000"))
    reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=interval)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
    lp = LoggerProvider(resource=resource)
    lp.add_log_record_processor(BatchLogRecordProcessor(_log_exporter(OTLPLogExporter())))
    set_logger_provider(lp)
    install_log_handler(lp)


def shutdown_telemetry() -> None:
    """Flush everything (the simulator calls this before it exits so the last sessions reach Grafana)."""
    from opentelemetry.logs import get_logger_provider

    for provider in (trace.get_tracer_provider(), metrics.get_meter_provider(), get_logger_provider()):
        if hasattr(provider, "force_flush"):
            provider.force_flush()
        if hasattr(provider, "shutdown"):
            provider.shutdown()


# ---------------------------------------------------------------- instruments
# Prometheus names after OTLP translation: counters get _total, histograms _bucket/_sum/_count.
# Counters carry no unit on purpose (a unit would be appended to the Prometheus name).

tracer = trace.get_tracer("aidoc")
meter = metrics.get_meter("aidoc")

_LATENCY_BUCKETS = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 45, 60, 120, 300]

tasks = meter.create_counter("aidoc_tasks", description="Tasks by workflow, status and traffic source")
task_latency = meter.create_histogram("aidoc_task_latency_seconds", unit="s", description="End-to-end task latency",
                                      explicit_bucket_boundaries_advisory=_LATENCY_BUCKETS)
task_confidence = meter.create_histogram("aidoc_task_confidence", description="Final task confidence (0-1)",
                                         explicit_bucket_boundaries_advisory=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
task_tokens = meter.create_histogram("aidoc_task_tokens", description="LLM tokens per task",
                                     explicit_bucket_boundaries_advisory=[100, 250, 500, 1000, 2500, 5000, 10000, 30000])
llm_tokens = meter.create_counter("aidoc_llm_tokens", description="LLM tokens by direction and model")
llm_cost = meter.create_counter("aidoc_llm_cost_usd", description="LLM cost in USD (0 for local models)")
llm_errors = meter.create_counter("aidoc_llm_errors", description="LLM call failures by model, kind and whether a retry recovered")
llm_calls = meter.create_counter("aidoc_llm_calls", description="LLM calls by model, purpose and status")
llm_latency = meter.create_histogram("aidoc_llm_latency_seconds", unit="s", description="LLM call latency",
                                     explicit_bucket_boundaries_advisory=_LATENCY_BUCKETS)
tool_calls = meter.create_counter("aidoc_tool_calls", description="Tool runs inside the MCP server by tool and status")
tool_latency = meter.create_histogram("aidoc_tool_latency_seconds", unit="s", description="Tool run latency (MCP server)",
                                      explicit_bucket_boundaries_advisory=_LATENCY_BUCKETS)
tool_retries = meter.create_counter("aidoc_tool_retries", description="Agent-side retries of a tool call")
tool_results = meter.create_counter("aidoc_tool_results", description="Agent-side tool outcome after retries by tool and status")
escalations = meter.create_counter("aidoc_escalations", description="Escalations to a human by workflow and reason")
guard_trips = meter.create_counter("aidoc_guard_trips", description="Agent guards that fired, by guard")
injection_flags = meter.create_counter("aidoc_injection_flags", description="Text that looks like a prompt injection, by where it was seen")
online_checks = meter.create_counter("aidoc_online_checks", description="Simulator online checker: task result vs ground truth")
shadow_runs = meter.create_counter("aidoc_shadow_runs", description="Shadow prompt runs: primary vs shadow result against ground truth")
drift_psi = meter.create_gauge("aidoc_drift_psi", description="Population stability index of a request feature, reference vs current")
feedback_counter = meter.create_counter("aidoc_feedback", description="User feedback on results (thumbs up/down) by workflow")
drift_ks = meter.create_gauge("aidoc_drift_ks_stat", description="Two-sample KS statistic, reference vs current")


# ---------------------------------------------------------------- task context

_task_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("aidoc_task_ctx", default=None)
_traffic_source: contextvars.ContextVar[str] = contextvars.ContextVar("aidoc_traffic_source", default="user")


def user_hash(user_id: str) -> str:
    return hashlib.sha256(user_id.encode()).hexdigest()[:12]


@contextmanager
def task_context(**values: Any) -> Iterator[dict]:
    """Attributes copied onto every span inside one task (session.id, user_id_hash, workflow...)."""
    ctx = {"traffic.source": _traffic_source.get(), **values}
    token = _task_ctx.set(ctx)
    try:
        yield ctx
    finally:
        _task_ctx.reset(token)


def set_task_attribute(key: str, value: Any) -> None:
    ctx = _task_ctx.get()
    if ctx is not None:
        ctx[key] = value


def current_source() -> str:
    return _traffic_source.get()


@contextmanager
def traffic_source(source: str) -> Iterator[None]:
    """Label everything inside as 'simulator', 'eval' or 'user' traffic (dashboards can split on it)."""
    token = _traffic_source.set(source)
    try:
        yield
    finally:
        _traffic_source.reset(token)


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[trace.Span]:
    s = get_settings()
    with tracer.start_as_current_span(name) as sp:
        sp.set_attribute("app.version", s.app_version)
        sp.set_attribute("prompt.version", effective_prompt_version())
        for k, v in (_task_ctx.get() or {}).items():
            if v is not None:
                sp.set_attribute(k, v)
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else str(v))
        yield sp


def mark_error(sp: trace.Span, message: str) -> None:
    """Span status ERROR: Tempo finds these with {status = error}; the failing-trace export reads them."""
    sp.set_status(Status(StatusCode.ERROR, redact(message)[:200]))
