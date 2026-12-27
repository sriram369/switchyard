from __future__ import annotations

import pytest
from conftest import Harness, chat, make_config

from switchyard.cache import CacheMode
from switchyard.config import load_config
from switchyard.engine import GatewayError, RequestContext

CTX = RequestContext(user="alice", feature="search")


async def test_first_target_serves_when_healthy(harness: Harness) -> None:
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "a/m1"
    assert [a.outcome for a in result.attempts] == ["ok"]
    assert [c[0] for c in harness.a.calls] == ["m1"]
    assert harness.b.calls == []


async def test_transient_error_is_retried_on_same_target(harness: Harness) -> None:
    harness.a.script("m1", 503)
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "a/m1"
    assert [(a.target, a.outcome, a.status) for a in result.attempts] == [
        ("a/m1", "error", 503),
        ("a/m1", "ok", 200),
    ]
    assert len(harness.sleeps) == 1 and 0 <= harness.sleeps[0] <= 0.1


async def test_fails_over_after_retries_are_exhausted(harness: Harness) -> None:
    harness.a.script("m1", 429, 503)
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "b/m2"
    assert [a.outcome for a in result.attempts] == ["error", "error", "ok"]


async def test_timeout_fails_over_without_retrying_the_hung_target(harness: Harness) -> None:
    harness.a.script("m1", "timeout")
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "b/m2"
    assert len(harness.a.calls) == 1  # A hung target is not retried.
    assert harness.sleeps == []


async def test_auth_error_fails_over_without_retrying(harness: Harness) -> None:
    harness.a.script("m1", 401)
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "b/m2"
    assert len(harness.a.calls) == 1
    assert harness.sleeps == []


async def test_rejection_tries_next_target_once_without_retry(harness: Harness) -> None:
    harness.a.script("m1", 400)  # e.g. OpenRouter's "not a valid model ID", or context too long.
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "b/m2"
    assert len(harness.a.calls) == 1
    assert harness.sleeps == []


async def test_rejections_do_not_open_the_circuit(harness: Harness) -> None:
    harness.a.script("m1", *[422] * 5)
    for text in "abcde":
        await harness.engine.complete(chat(text=text), CTX)
    assert len(harness.a.calls) == 5  # Still tried every time: the target isn't unhealthy.


async def test_rejected_by_every_target_returns_the_4xx(harness: Harness) -> None:
    harness.a.script("m1", 400)
    harness.b.script("m2", 413)
    with pytest.raises(GatewayError) as err:
        await harness.engine.complete(chat(), CTX)
    assert err.value.status == 413
    assert err.value.code == "upstream_rejected_request"


async def test_mixed_rejection_and_outage_is_a_502(harness: Harness) -> None:
    harness.a.script("m1", 400)
    harness.b.script("m2", 503, 503)
    with pytest.raises(GatewayError) as err:
        await harness.engine.complete(chat(), CTX)
    assert err.value.status == 502


async def test_all_targets_failing_is_a_502(harness: Harness) -> None:
    harness.a.script("m1", 500, 500)
    harness.b.script("m2", 502, 502)
    with pytest.raises(GatewayError) as err:
        await harness.engine.complete(chat(), CTX)
    assert err.value.status == 502
    assert err.value.code == "all_targets_failed"
    assert len(err.value.attempts) == 4


async def test_open_circuit_skips_a_dead_target(harness: Harness) -> None:
    # Threshold is 3: two failures on request 1, one more on request 2 opens a/m1.
    harness.a.script("m1", 503, 503, 503)
    await harness.engine.complete(chat(text="one"), CTX)
    await harness.engine.complete(chat(text="two"), CTX)
    calls_before = len(harness.a.calls)

    result = await harness.engine.complete(chat(text="three"), CTX)
    assert len(harness.a.calls) == calls_before  # Not even attempted.
    assert [a.outcome for a in result.attempts] == ["circuit_open", "ok"]
    assert result.target == "b/m2"


async def test_circuit_probes_again_after_reset_window(harness: Harness) -> None:
    harness.a.script("m1", 503, 503, 503)
    await harness.engine.complete(chat(text="one"), CTX)
    await harness.engine.complete(chat(text="two"), CTX)
    harness.clock.advance(31)
    result = await harness.engine.complete(chat(text="three"), CTX)
    assert result.target == "a/m1"  # The probe succeeded and closed the circuit.


async def test_every_circuit_open_is_a_503(harness: Harness) -> None:
    harness.b.script("big", *[503] * 3)
    for text in ("one", "two"):
        with pytest.raises(GatewayError):
            await harness.engine.complete(chat("smart", text), CTX)
    with pytest.raises(GatewayError) as err:
        await harness.engine.complete(chat("smart", "three"), CTX)
    assert err.value.status == 503
    assert err.value.code == "all_circuits_open"


async def test_deadline_stops_retrying() -> None:
    from conftest import make_config

    config = make_config(
        providers={
            "a": {"kind": "mock", "timeout_s": 4.9},
            "b": {"kind": "mock", "timeout_s": 4.9},
        },
        resilience={"attempts_per_target": 5, "request_deadline_s": 10, "backoff_base_s": 0},
    )
    harness = Harness(config, latency_s=4.0)
    harness.a.script("m1", *[503] * 5)  # Slow failures: each takes 4 s.
    with pytest.raises(GatewayError) as err:
        await harness.engine.complete(chat(), CTX)
    assert err.value.status == 504
    assert len(harness.a.calls) == 3  # 0s, 4s, 8s; at 12s the deadline has passed.
    # Each call's timeout is the provider timeout, capped by the time left on the deadline.
    assert [round(c[2], 1) for c in harness.a.calls] == [4.9, 4.9, 2.0]


async def test_cost_comes_from_price_table(harness: Harness) -> None:
    result = await harness.engine.complete(chat(), CTX)
    # 1000 prompt tokens at $1/M + 500 completion tokens at $2/M.
    assert result.cost_usd == pytest.approx(0.002)
    assert result.cost_source == "price_table"


async def test_provider_reported_cost_wins(harness: Harness) -> None:
    harness.a.script("m1", {"cost": 0.0007})
    result = await harness.engine.complete(chat(), CTX)
    assert result.cost_usd == pytest.approx(0.0007)
    assert result.cost_source == "provider"


async def test_deterministic_requests_are_cached(harness: Harness) -> None:
    first = await harness.engine.complete(chat(temperature=0), CTX)
    second = await harness.engine.complete(chat(temperature=0), CTX)
    assert (first.cache, second.cache) == ("miss", "hit")
    assert second.body == first.body
    assert second.cost_usd == 0
    assert len(harness.a.calls) == 1

    totals = (await harness.ledger.totals("feature"))["search"]
    assert totals.requests == 2
    assert totals.cache_hits == 1
    assert totals.cost_usd == pytest.approx(0.002)
    assert totals.saved_usd == pytest.approx(0.002)


async def test_sampled_requests_are_not_cached_unless_forced(harness: Harness) -> None:
    first = await harness.engine.complete(chat(temperature=0.7), CTX)
    assert first.cache == "skip"
    forced = RequestContext(user="alice", feature="search", cache_mode=CacheMode.FORCE)
    await harness.engine.complete(chat(temperature=0.7), forced)
    hit = await harness.engine.complete(chat(temperature=0.7), forced)
    assert hit.cache == "hit"


async def test_bypass_skips_cache(harness: Harness) -> None:
    await harness.engine.complete(chat(temperature=0), CTX)
    bypass = RequestContext(cache_mode=CacheMode.BYPASS)
    result = await harness.engine.complete(chat(temperature=0), bypass)
    assert result.cache == "skip"
    assert len(harness.a.calls) == 2


async def test_unknown_model_is_a_404(harness: Harness) -> None:
    with pytest.raises(GatewayError) as err:
        await harness.engine.complete(chat("gpt-9"), CTX)
    assert err.value.status == 404
    assert "available: auto, fast, smart" in err.value.message


async def test_auto_routes_hard_requests_to_smart(harness: Harness) -> None:
    easy = await harness.engine.complete(chat("auto", "what's the capital of France?"), CTX)
    hard = await harness.engine.complete(
        chat("auto", "Debug this step by step:\n```py\ndef f(x): return x/0\n```"), CTX
    )
    assert easy.decision.route == "fast"
    assert hard.decision.route == "smart"
    assert hard.decision.reason == "auto score=0.60 (code+reasoning)"


async def test_payload_passes_through_with_model_substituted(harness: Harness) -> None:
    tools = [{"type": "function", "function": {"name": "send_email", "parameters": {}}}]
    await harness.engine.complete(chat(tools=tools, tool_choice="auto"), CTX)
    model, payload, _ = harness.a.calls[0]
    assert model == "m1"
    assert payload["tools"] == tools
    assert payload["tool_choice"] == "auto"


async def test_ledger_outage_does_not_fail_the_request(harness: Harness) -> None:
    async def broken(*args: object, **kwargs: object) -> None:
        raise ConnectionError("postgres down")

    harness.ledger.record = broken  # type: ignore[method-assign]
    result = await harness.engine.complete(chat(), CTX)
    assert result.target == "a/m1"


async def test_a_slow_success_cannot_outlive_the_attempt_timeout() -> None:
    """A provider that answers successfully but too late is cut off at its timeout."""
    from switchyard.accounting import MemoryLedger
    from switchyard.cache import MemoryCache
    from switchyard.engine import Engine
    from switchyard.providers import MockProvider

    config = make_config(
        providers={"a": {"kind": "mock", "timeout_s": 0.05}, "b": {"kind": "mock", "timeout_s": 1}},
        resilience={"request_deadline_s": 5},
    )
    slow, fast = MockProvider("a", latency_ms=300), MockProvider("b")
    engine = Engine(
        config,
        {"a": slow, "b": fast},
        cache=MemoryCache(max_entries=10, ttl_s=10),
        ledger=MemoryLedger(),
    )
    result = await engine.complete(chat(), CTX)
    assert result.target == "b/m2"
    assert "timed out after 0.1s" in (result.attempts[0].error or "")
    assert result.attempts[0].latency_ms < 200


async def test_a_route_can_have_its_own_time_limit() -> None:
    config = make_config().model_dump()
    config["routes"]["smart"]["timeout_s"] = 28
    h = Harness(make_config(routes=config["routes"]))
    await h.engine.complete(chat("smart"), RequestContext())
    await h.engine.complete(chat("fast"), RequestContext())
    assert (h.b.calls[0][2], h.a.calls[0][2]) == (28, 20)
    config["routes"]["smart"]["timeout_s"] = 30
    with pytest.raises(ValueError, match="route 'smart' timeout_s 30 must be under half"):
        make_config(routes=config["routes"])


def test_the_starter_config_leaves_time_for_a_backup() -> None:
    config = load_config("src/switchyard/templates/openrouter.yaml")
    slowest = {
        r: max(config.timeout_for(r, t) for t in config.routes[r].targets) for r in config.routes
    }
    assert slowest == {"fast": 45, "smart": 150, "best": 240}
