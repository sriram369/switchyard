"""The public demo: limits, budget, fault injection, and its HTTP contract with the website."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from conftest import FakeClock, Harness, make_config

from switchyard.app import create_app
from switchyard.demo import Demo, DemoRequest, client_ip
from switchyard.engine import GatewayError, RequestContext
from switchyard.limits import MemoryCounters
from switchyard.telemetry import JsonLinesExporter

DEMO = {
    "enabled": True,
    "routes": ["auto", "fast"],
    "per_ip_per_minute": 3,
    "global_per_minute": 5,
    "daily_budget_usd": 100.0,
    "max_prompt_chars": 50,
    "max_tokens": 64,
    "allowed_origins": ["https://site.example"],
    "extra_params": {"reasoning": {"effort": "low"}, "max_tokens": 9999},
}


@pytest.fixture
def harness() -> Harness:
    return Harness(make_config(demo=DEMO))


@pytest.fixture
def demo(harness: Harness) -> tuple[Demo, FakeClock]:
    clock = FakeClock()
    return Demo(harness.config.demo, harness.engine, MemoryCounters(clock), clock), clock


async def test_demo_runs_the_real_engine_with_capped_tokens(
    harness: Harness, demo: tuple[Demo, FakeClock]
) -> None:
    d, _ = demo
    result = await d.chat(DemoRequest(prompt="hi", route="fast"), ip="1.1.1.1")
    assert result["target"] == "a/m1"
    assert result["attempts"][0]["outcome"] == "ok"
    sent = harness.a.calls[0][1]
    assert sent["max_tokens"] == 64  # The cap wins over extra_params.
    assert sent["temperature"] == 0
    assert sent["reasoning"] == {"effort": "low"}
    assert result["budget"]["requests_left_this_minute"] == 2


async def test_simulated_outage_fails_over_without_opening_the_shared_circuit(
    harness: Harness, demo: tuple[Demo, FakeClock]
) -> None:
    d, clock = demo
    for i in range(3):  # More injected failures than the breaker threshold.
        clock.advance(60)
        result = await d.chat(
            DemoRequest(prompt=f"q{i}", route="fast", simulate_outage=True, use_cache=False),
            ip="1.1.1.1",
        )
        assert result["target"] == "b/m2"
        assert [a["outcome"] for a in result["attempts"]] == ["error", "error", "ok"]
        assert "injected fault" in result["attempts"][0]["error"]
    assert harness.a.calls == []  # The injected target is never actually called.
    normal = await harness.engine.complete(
        {"model": "fast", "messages": [{"role": "user", "content": "x"}]}, RequestContext()
    )
    assert normal.target == "a/m1"  # Everyone else still uses the healthy primary.


async def test_second_identical_request_hits_the_cache_for_free(
    demo: tuple[Demo, FakeClock],
) -> None:
    d, _ = demo
    first = await d.chat(DemoRequest(prompt="same", route="fast"), ip="1.1.1.1")
    second = await d.chat(DemoRequest(prompt="same", route="fast"), ip="1.1.1.1")
    assert (first["cache"], second["cache"]) == ("miss", "hit")
    assert second["cost_usd"] == 0
    assert second["attempts"] == []


async def test_per_ip_limit(demo: tuple[Demo, FakeClock]) -> None:
    d, clock = demo
    for i in range(3):
        await d.chat(DemoRequest(prompt=f"q{i}", route="fast"), ip="1.1.1.1")
    with pytest.raises(GatewayError) as err:
        await d.chat(DemoRequest(prompt="q4", route="fast"), ip="1.1.1.1")
    assert (err.value.status, err.value.code) == (429, "rate_limited")
    await d.chat(DemoRequest(prompt="q5", route="fast"), ip="2.2.2.2")  # Others unaffected.
    clock.advance(60)
    await d.chat(DemoRequest(prompt="q6", route="fast"), ip="1.1.1.1")  # New window.


async def test_global_limit(demo: tuple[Demo, FakeClock]) -> None:
    d, _ = demo
    for i in range(5):
        await d.chat(DemoRequest(prompt=f"q{i}", route="fast"), ip=f"10.0.0.{i}")
    with pytest.raises(GatewayError) as err:
        await d.chat(DemoRequest(prompt="q", route="fast"), ip="10.0.0.99")
    assert err.value.code == "rate_limited"


async def test_daily_budget_stops_spending() -> None:
    harness = Harness(make_config(demo={**DEMO, "daily_budget_usd": 0.005}))
    clock = FakeClock()
    d = Demo(harness.config.demo, harness.engine, MemoryCounters(clock), clock)
    # Each call costs $0.002 at the test price table; the cap is $0.005.
    for i in range(3):
        clock.advance(60)
        await d.chat(DemoRequest(prompt=f"q{i}", route="fast", use_cache=False), ip="1.1.1.1")
    clock.advance(60)
    with pytest.raises(GatewayError) as err:
        await d.chat(DemoRequest(prompt="q", route="fast", use_cache=False), ip="1.1.1.1")
    assert (err.value.status, err.value.code) == (503, "demo_budget_exhausted")
    clock.advance(86400)  # Next UTC day.
    await d.chat(DemoRequest(prompt="q", route="fast", use_cache=False), ip="1.1.1.1")


async def test_disallowed_route_and_long_prompt_are_rejected(
    demo: tuple[Demo, FakeClock],
) -> None:
    d, _ = demo
    with pytest.raises(GatewayError, match="route"):
        await d.chat(DemoRequest(prompt="hi", route="smart"), ip="1.1.1.1")
    with pytest.raises(GatewayError, match="50 characters"):
        await d.chat(DemoRequest(prompt="x" * 51, route="fast"), ip="1.1.1.1")


def test_client_ip_trusts_the_proxy_header_only_when_configured() -> None:
    assert client_ip("203.0.113.9, 10.0.0.1", "10.0.0.1", trust_forwarded=True) == "203.0.113.9"
    assert client_ip(None, "127.0.0.1", trust_forwarded=True) == "127.0.0.1"
    # Untrusted: a caller rotating the header can't dodge the per-IP limit.
    assert client_ip("203.0.113.9", "198.51.100.7", trust_forwarded=False) == "198.51.100.7"


async def test_spoofed_forwarded_for_does_not_reset_the_ip_limit(
    client: httpx.AsyncClient,
) -> None:
    codes = []
    for i in range(4):
        response = await client.post(
            "/demo/chat",
            json={"prompt": f"q{i}", "route": "fast"},
            headers={"x-forwarded-for": f"203.0.113.{i}"},
        )
        codes.append(response.status_code)
    assert codes == [200, 200, 200, 429]  # per_ip_per_minute is 3, keyed on the real peer.


def test_demo_routes_are_validated() -> None:
    with pytest.raises(ValueError, match="unknown route"):
        make_config(demo={"enabled": True, "routes": ["nope"]})


def test_disabled_demo_does_not_constrain_the_config() -> None:
    make_config(auto=None)  # The demo's default routes include "auto"; it is off, so this is fine.


# --- over HTTP, as the website calls it -------------------------------------------------------


@pytest.fixture
async def client(harness: Harness) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(harness.config, harness.engine)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        yield c


async def test_demo_http_contract(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/demo/chat",
        json={"prompt": "hi", "route": "auto", "simulate_outage": False, "use_cache": True},
        headers={"origin": "https://site.example"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://site.example"
    body = response.json()
    assert set(body) == {
        "request_id",
        "reply",
        "route",
        "route_reason",
        "target",
        "attempts",
        "cache",
        "cost_usd",
        "cost_source",
        "latency_ms",
        "budget",
        "instance",
        "state",
    }
    assert body["state"] == "memory"
    stats = (await client.get("/demo/stats")).json()
    assert stats["requests_today"] == 1
    assert stats["routes"] == ["auto", "fast"]
    assert stats["instance"] == body["instance"]


async def test_demo_rejects_unknown_fields_and_other_origins(client: httpx.AsyncClient) -> None:
    response = await client.post("/demo/chat", json={"prompt": "hi", "model": "smart"})
    assert response.status_code == 400
    preflight = await client.options(
        "/demo/chat",
        headers={"origin": "https://evil.example", "access-control-request-method": "POST"},
    )
    assert "access-control-allow-origin" not in preflight.headers


async def test_upstream_failure_body_lists_attempts(
    client: httpx.AsyncClient, harness: Harness
) -> None:
    harness.a.script("m1", 500, 500)
    harness.b.script("m2", 500, 500)
    response = await client.post("/demo/chat", json={"prompt": "hi", "route": "fast"})
    assert response.status_code == 502
    attempts = response.json()["error"]["attempts"]
    assert [a["status"] for a in attempts] == [500, 500, 500, 500]


async def test_demo_is_off_unless_enabled() -> None:
    app = create_app(make_config(), Harness().engine)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gw") as c:
        assert (await c.post("/demo/chat", json={"prompt": "hi"})).status_code == 404


# --- tracing ----------------------------------------------------------------------------------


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
