"""Tracing: one span per request and one per upstream attempt."""

from __future__ import annotations

import json
from typing import Any

from conftest import Harness

from switchyard.engine import RequestContext
from switchyard.telemetry import JsonLinesExporter


async def test_spans_record_every_attempt(tmp_path: Any) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    import switchyard.engine as engine_module

    path = tmp_path / "spans.jsonl"
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(JsonLinesExporter(str(path))))
    harness = Harness()
    original = engine_module.tracer
    engine_module.tracer = provider.get_tracer("test")
    try:
        harness.a.script("m1", 503)
        await harness.engine.complete(
            {"model": "fast", "messages": [{"role": "user", "content": "x"}]}, RequestContext()
        )
    finally:
        engine_module.tracer = original
    spans = [json.loads(line) for line in path.read_text().splitlines()]
    names = [s["name"] for s in spans]
    assert names == [
        "switchyard.upstream_attempt",
        "switchyard.upstream_attempt",
        "switchyard.chat_completion",
    ]
    root = spans[-1]
    assert all(s["trace_id"] == root["trace_id"] for s in spans)
    assert spans[0]["attributes"]["switchyard.outcome"] == "error"
    assert spans[0]["attributes"]["http.response.status_code"] == 503
    assert root["attributes"]["switchyard.target"] == "a/m1"
    assert root["attributes"]["switchyard.attempts"] == 2
