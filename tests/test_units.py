"""Config, auth, cache, breaker and the OpenAI-compatible provider, each in isolation."""

from __future__ import annotations

import json
import random
from typing import Any

import httpx
import pytest
from conftest import FakeClock, chat, make_config
from pydantic import ValidationError

from switchyard.auth import AuthError, KeyRing, parse_keys
from switchyard.cache import CacheMode, MemoryCache, cache_key, is_cacheable
from switchyard.config import AuthConfig, load_config
from switchyard.providers import Disposition, OpenAICompatProvider, ProviderError
from switchyard.resilience import (
    BreakerState,
    CircuitBreaker,
    MemoryBreakerStore,
    backoff_delay,
)

# --- config -----------------------------------------------------------------------------------


def test_shipped_configs_are_valid() -> None:
    assert set(load_config("switchyard.yaml").routes) == {"fast", "smart"}
    assert load_config("examples/mock.yaml").auth.required is False


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValidationError, match="unknown provider 'zzz'"):
        make_config(
            routes={
                "x": {
                    "targets": [
                        {"provider": "zzz", "model": "m", "input_per_mtok": 0, "output_per_mtok": 0}
                    ]
                }
            },
            auto=None,
        )


def test_auto_is_a_reserved_route_name() -> None:
    target = {"provider": "a", "model": "m", "input_per_mtok": 0, "output_per_mtok": 0}
    with pytest.raises(ValidationError, match="reserved"):
        make_config(routes={"auto": {"targets": [target]}}, auto=None)


def test_typos_in_config_are_errors() -> None:
    with pytest.raises(ValidationError):
        make_config(cache={"enabeld": True})


# --- auth -------------------------------------------------------------------------------------


def test_keys_parse_to_names() -> None:
    assert parse_keys(" alice:aaaaaaaaaaaaaaaa , bob:bbbbbbbbbbbbbbbb ") == {
        "aaaaaaaaaaaaaaaa": "alice",
        "bbbbbbbbbbbbbbbb": "bob",
    }


@pytest.mark.parametrize("raw", ["alice", "alice:short", ":aaaaaaaaaaaaaaaa"])
def test_malformed_keys_are_rejected(raw: str) -> None:
    with pytest.raises(AuthError):
        parse_keys(raw)


def test_optional_auth_still_rejects_wrong_keys_when_keys_exist() -> None:
    ring = KeyRing.from_config(
        AuthConfig(required=False), {"SWITCHYARD_API_KEYS": "alice:aaaaaaaaaaaaaaaa"}
    )
    assert ring.client_for(None) is None
    assert ring.client_for("Bearer aaaaaaaaaaaaaaaa") == "alice"
    with pytest.raises(AuthError):
        ring.client_for("Bearer wrong")


# --- cache ------------------------------------------------------------------------------------


def test_cache_key_ignores_non_semantic_fields() -> None:
    base = chat(temperature=0)
    assert cache_key("fast", base) == cache_key("fast", {**base, "user": "x", "model": "auto"})
    assert cache_key("fast", base) != cache_key("smart", base)
    assert cache_key("fast", base) != cache_key("fast", {**base, "temperature": 0.1})


def test_only_deterministic_requests_cache_by_default() -> None:
    assert is_cacheable(chat(temperature=0), CacheMode.AUTO)
    assert not is_cacheable(chat(), CacheMode.AUTO)  # OpenAI's default temperature is 1.
    assert not is_cacheable(chat(temperature=0, n=3), CacheMode.AUTO)
    assert is_cacheable(chat(), CacheMode.FORCE)
    assert not is_cacheable(chat(temperature=0), CacheMode.BYPASS)


async def test_memory_cache_expires_and_evicts() -> None:
    clock = FakeClock()
    cache = MemoryCache(max_entries=2, ttl_s=10, clock=clock)
    await cache.set("a", {"v": 1})
    await cache.set("b", {"v": 2})
    assert await cache.get("a") == {"v": 1}  # Touch "a" so "b" is least recently used.
    await cache.set("c", {"v": 3})
    assert await cache.get("b") is None
    clock.advance(10)
    assert await cache.get("a") is None


async def test_cached_values_cannot_be_mutated_by_callers() -> None:
    cache = MemoryCache(max_entries=2, ttl_s=10)
    await cache.set("a", {"v": [1]})
    got = await cache.get("a")
    assert got is not None
    got["v"].append(2)
    assert await cache.get("a") == {"v": [1]}


# --- resilience -------------------------------------------------------------------------------


def make_breaker(clock: FakeClock) -> CircuitBreaker:
    return CircuitBreaker(
        MemoryBreakerStore(clock),
        "p/m",
        failure_threshold=2,
        reset_after_s=5,
        probe_timeout_s=60,
    )


async def test_breaker_lifecycle() -> None:
    clock = FakeClock()
    breaker = make_breaker(clock)
    await breaker.record_failure()
    assert await breaker.allow()
    await breaker.record_failure()
    assert await breaker.state() is BreakerState.OPEN
    assert not await breaker.allow()

    clock.advance(5)
    assert await breaker.state() is BreakerState.HALF_OPEN
    assert await breaker.allow()  # One probe...
    assert not await breaker.allow()  # ...at a time.
    await breaker.record_failure()
    assert await breaker.state() is BreakerState.OPEN  # Failed probe: a full new window.

    clock.advance(5)
    assert await breaker.allow()
    await breaker.record_success()
    assert await breaker.state() is BreakerState.CLOSED


async def test_success_resets_the_failure_count() -> None:
    breaker = make_breaker(FakeClock())
    await breaker.record_failure()
    await breaker.record_success()
    await breaker.record_failure()
    assert await breaker.state() is BreakerState.CLOSED


async def test_released_probe_can_be_retaken() -> None:
    clock = FakeClock()
    breaker = make_breaker(clock)
    await breaker.record_failure()
    await breaker.record_failure()
    clock.advance(5)
    assert await breaker.allow()
    await breaker.release_probe()
    assert await breaker.allow()


class BrokenStore(MemoryBreakerStore):
    async def snapshot(self, key: str) -> tuple[bool, int]:
        raise ConnectionError("redis down")

    async def add_failure(self, key: str, ttl_s: float) -> int:
        raise ConnectionError("redis down")


async def test_broken_store_fails_open() -> None:
    breaker = CircuitBreaker(
        BrokenStore(), "p/m", failure_threshold=1, reset_after_s=5, probe_timeout_s=60
    )
    await breaker.record_failure()  # Logged, not raised.
    assert await breaker.allow()


def test_backoff_is_bounded_full_jitter() -> None:
    rng = random.Random(1)
    for attempt in range(10):
        delay = backoff_delay(attempt, base_s=0.2, max_s=2.0, rng=rng)
        assert 0 <= delay <= min(2.0, 0.2 * 2**attempt)


# --- OpenAI-compatible provider ---------------------------------------------------------------


def provider_with(handler: Any) -> tuple[OpenAICompatProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)  # type: ignore[no-any-return]

    client = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return OpenAICompatProvider("or", base_url="https://up/v1/", api_key="k", client=client), seen


OK_BODY = {
    "choices": [{"message": {"role": "assistant", "content": "x"}}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 4, "cost": 0.01},
}


async def test_provider_sends_model_key_and_passthrough_fields() -> None:
    provider, seen = provider_with(lambda r: httpx.Response(200, json=OK_BODY))
    result = await provider.chat(chat(tools=[{"type": "function"}]), model="up/m", timeout_s=5)
    sent = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://up/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer k"
    assert sent["model"] == "up/m"
    assert sent["tools"] == [{"type": "function"}]
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (3, 4)


@pytest.mark.parametrize(
    ("status", "disposition"),
    [
        (429, Disposition.RETRY),
        (500, Disposition.RETRY),
        (503, Disposition.RETRY),
        (401, Disposition.FAILOVER),
        (402, Disposition.FAILOVER),
        (403, Disposition.FAILOVER),
        (400, Disposition.REJECTED),
        (404, Disposition.REJECTED),
        (413, Disposition.REJECTED),
        (422, Disposition.REJECTED),
    ],
)
async def test_http_errors_are_classified(status: int, disposition: Disposition) -> None:
    provider, _ = provider_with(
        lambda r: httpx.Response(status, json={"error": {"message": "nope"}})
    )
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="m", timeout_s=5)
    assert err.value.disposition is disposition
    assert err.value.status == status
    assert "nope" in str(err.value)


async def test_timeouts_and_connection_errors_are_retryable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    provider, _ = provider_with(boom)
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="m", timeout_s=5)
    assert err.value.disposition is Disposition.RETRY


async def test_200_without_choices_is_retryable() -> None:
    provider, _ = provider_with(lambda r: httpx.Response(200, json={"error": {"code": 502}}))
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="m", timeout_s=5)
    assert err.value.disposition is Disposition.RETRY
