"""OpenTelemetry setup. Spans go to the OTLP endpoint (grafana/otel-lgtm in compose).

If OTEL_EXPORTER_OTLP_ENDPOINT is unset (unit tests, CI), tracing is a no-op.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import metrics, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from common.config import get_settings
from common.redaction import redact

_initialised = False


class RedactingSpanProcessor(SpanProcessor):
    """Masks PII in string attributes. Runs on_start-free: attributes are made
    immutable when a span ends, so redaction is applied when they are set,
    by wrapping set_attribute on every new span."""

    def on_start(self, span, parent_context=None) -> None:  # type: ignore[override]
        original = span.set_attribute

        def set_attribute(key, value):
            return original(key, redact(value) if isinstance(value, str) else value)

        span.set_attribute = set_attribute  # type: ignore[method-assign]


def setup_telemetry(service_name: str) -> None:
    global _initialised
    if _initialised:
        return
    _initialised = True
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

    s = get_settings()
    resource = Resource.create(
        {"service.name": service_name, "service.version": s.app_version, "deployment.environment": os.getenv("APP_ENV", "dev")}
    )
    tp = TracerProvider(resource=resource)
    tp.add_span_processor(RedactingSpanProcessor())
    tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tp)
    reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=10_000)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))


tracer = trace.get_tracer("aidoc")
meter = metrics.get_meter("aidoc")

llm_tokens = meter.create_counter("aidoc_llm_tokens", unit="token", description="LLM tokens by direction and model")
llm_cost = meter.create_counter("aidoc_llm_cost_usd", unit="USD", description="LLM cost")
llm_errors = meter.create_counter("aidoc_llm_errors", description="LLM call failures by model, kind and whether a retry recovered")
tool_calls = meter.create_counter("aidoc_tool_calls", description="Tool calls by tool and status")
task_latency = meter.create_histogram("aidoc_task_latency_seconds", unit="s", description="End-to-end task latency")
tasks = meter.create_counter("aidoc_tasks", description="Tasks by workflow and outcome")


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[trace.Span]:
    s = get_settings()
    with tracer.start_as_current_span(name) as sp:
        sp.set_attribute("app.version", s.app_version)
        sp.set_attribute("prompt.version", s.prompt_version)
        for k, v in attributes.items():
            if v is not None:
                sp.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else str(v))
        yield sp
