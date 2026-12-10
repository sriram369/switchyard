"""OpenTelemetry tracing and the structured access log.

Spans: one `switchyard.chat_completion` per request, with one `switchyard.upstream_attempt` child
per upstream call, so a trace shows every retry and failover with its latency.

Export is off unless configured, and the OpenTelemetry API is a no-op without an SDK, so an
unconfigured gateway pays nothing:
  OTEL_EXPORTER_OTLP_ENDPOINT  send spans to any OTLP/HTTP collector (Honeycomb, Grafana, Jaeger)
  SWITCHYARD_TRACE_FILE        append spans as JSON lines (used by the benchmarks)
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Sequence
from contextvars import ContextVar
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

tracer = trace.get_tracer("switchyard")
access_log = logging.getLogger("switchyard.access")
# Set per request by the HTTP layer so logs and spans can be joined to the client's request.
request_id: ContextVar[str] = ContextVar("switchyard_request_id", default="")


def configure_tracing(environ: dict[str, str] | None = None) -> str:
    """Install an SDK tracer provider if any exporter is configured. Returns a description."""
    env = os.environ if environ is None else environ
    otlp = env.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    trace_file = env.get("SWITCHYARD_TRACE_FILE")
    if not otlp and not trace_file:
        return "off"

    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(
        resource=Resource.create({"service.name": env.get("OTEL_SERVICE_NAME", "switchyard")})
    )
    kinds = []
    if otlp:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        kinds.append("otlp")
    if trace_file:
        provider.add_span_processor(BatchSpanProcessor(JsonLinesExporter(trace_file)))
        kinds.append("file")
    trace.set_tracer_provider(provider)
    return "+".join(kinds)


class JsonLinesExporter(SpanExporter):
    """Writes finished spans as one JSON object per line."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        lines = [json.dumps(_span_dict(span), separators=(",", ":")) for span in spans]
        with self._lock, open(self._path, "a") as f:
            f.write("\n".join(lines) + "\n")
        return SpanExportResult.SUCCESS


def _span_dict(span: ReadableSpan) -> dict[str, Any]:
    ctx = span.get_span_context()
    parent = span.parent
    start, end = span.start_time or 0, span.end_time or 0
    return {
        "trace_id": f"{ctx.trace_id:032x}" if ctx else None,
        "span_id": f"{ctx.span_id:016x}" if ctx else None,
        "parent_id": f"{parent.span_id:016x}" if parent else None,
        "name": span.name,
        "start_ns": start,
        "duration_ms": round((end - start) / 1e6, 3),
        "status": span.status.status_code.name,
        "attributes": dict(span.attributes or {}),
    }


def log_access(**fields: Any) -> None:
    """One JSON line per request: what happened, never the prompt or the reply."""
    if access_log.isEnabledFor(logging.INFO):
        line = {"request_id": request_id.get(), **fields}
        access_log.info(json.dumps(line, separators=(",", ":"), default=str))
