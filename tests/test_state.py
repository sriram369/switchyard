"""Shared-state backends against real Redis and Postgres.

Set SWITCHYARD_TEST_REDIS_URL and SWITCHYARD_TEST_DATABASE_URL to run them (CI does). Each test
uses a unique key prefix or a fresh table, so runs never see each other's state.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest
from conftest import chat, make_config

from switchyard.accounting import UsageRecord
from switchyard.engine import Engine, RequestContext
from switchyard.resilience import BreakerState, CircuitBreaker
from switchyard.state import (
    PostgresLedger,
    RedisBreakerStore,
    RedisCache,
    StateConfigError,
    build_state,
)

REDIS_URL = os.environ.get("SWITCHYARD_TEST_REDIS_URL")
DATABASE_URL = os.environ.get("SWITCHYARD_TEST_DATABASE_URL")
needs_redis = pytest.mark.skipif(not REDIS_URL, reason="SWITCHYARD_TEST_REDIS_URL not set")
needs_postgres = pytest.mark.skipif(not DATABASE_URL, reason="SWITCHYARD_TEST_DATABASE_URL not set")


@pytest.fixture
async def redis_client() -> AsyncIterator[Any]:
    import redis.asyncio as redis

    client = redis.from_url(REDIS_URL)
    yield client
    await client.aclose()


@pytest.fixture
def prefix() -> str:
    return f"test-{uuid.uuid4().hex[:12]}"


# --- selection ----------------------------------------------------------------------------------


def test_memory_by_default() -> None:
    state = build_state(make_config(), {})
    assert state.description == "cache+breakers=memory, ledger=memory"


def test_require_shared_refuses_memory() -> None:
    config = make_config(state={"require_shared": True})
    with pytest.raises(StateConfigError, match="REDIS_URL, DATABASE_URL"):
        build_state(config, {})


def test_env_var_names_are_configurable() -> None:
    config = make_config(state={"redis_url_env": "KV_URL", "database_url_env": "PG_URL"})
    state = build_state(config, {"KV_URL": "redis://localhost:1", "PG_URL": "postgresql://x"})
    assert state.description == "cache+breakers=redis, ledger=postgres"


# --- Redis --------------------------------------------------------------------------------------


@needs_redis
async def test_redis_cache_round_trip_and_ttl(redis_client: Any, prefix: str) -> None:
    cache = RedisCache(redis_client, prefix=prefix, ttl_s=0.2)
    await cache.set("k", {"body": {"x": 1}, "cost_usd": 0.5})
    assert await cache.get("k") == {"body": {"x": 1}, "cost_usd": 0.5}
    await asyncio.sleep(0.3)
    assert await cache.get("k") is None


async def test_redis_cache_errors_are_misses() -> None:
    import redis.asyncio as redis

    dead = redis.from_url("redis://127.0.0.1:1", socket_connect_timeout=0.2)
    cache = RedisCache(dead, prefix="x", ttl_s=10)
    await cache.set("k", {"v": 1})  # Logged, not raised.
    assert await cache.get("k") is None
    await dead.aclose()


@needs_redis
async def test_redis_breaker_shared_across_instances(redis_client: Any, prefix: str) -> None:
    """Two breakers over one Redis behave like two serverless instances."""

    def instance() -> CircuitBreaker:
        return CircuitBreaker(
            RedisBreakerStore(redis_client, prefix=prefix),
            "p/m",
            failure_threshold=2,
            reset_after_s=0.3,
            probe_timeout_s=5,
        )

    one, two = instance(), instance()
    await one.record_failure()
    await two.record_failure()  # Failures from different instances add up.
    assert await one.state() is BreakerState.OPEN
    assert not await two.allow()

    await asyncio.sleep(0.35)  # The open key's expiry is the reset timer.
    assert await two.state() is BreakerState.HALF_OPEN
    assert await one.allow()  # Exactly one probe across all instances.
    assert not await two.allow()

    await one.record_success()
    assert await two.state() is BreakerState.CLOSED


@needs_redis
async def test_engine_cache_hits_across_instances(redis_client: Any, prefix: str) -> None:
    from conftest import ScriptedProvider

    from switchyard.accounting import MemoryLedger

    config = make_config()

    def instance() -> tuple[Engine, ScriptedProvider]:
        a, b = ScriptedProvider("a"), ScriptedProvider("b")
        engine = Engine(
            config,
            {"a": a, "b": b},
            cache=RedisCache(redis_client, prefix=prefix, ttl_s=60),
            ledger=MemoryLedger(),
            breakers=RedisBreakerStore(redis_client, prefix=prefix),
        )
        return engine, a

    first, a1 = instance()
    second, a2 = instance()
    await first.complete(chat(temperature=0), RequestContext())
    hit = await second.complete(chat(temperature=0), RequestContext())
    assert hit.cache == "hit"
    assert (len(a1.calls), len(a2.calls)) == (1, 0)


# --- Postgres -----------------------------------------------------------------------------------


@pytest.fixture
async def ledger() -> AsyncIterator[PostgresLedger]:
    import psycopg

    async with await psycopg.AsyncConnection.connect(DATABASE_URL or "", autocommit=True) as c:
        await c.execute("DROP TABLE IF EXISTS usage_events")
    ledger = PostgresLedger(DATABASE_URL or "")
    yield ledger
    await ledger.aclose()


def record(user: str, feature: str, cost: float, *, hit: bool = False) -> UsageRecord:
    return UsageRecord(
        user=user,
        feature=feature,
        route="fast",
        target="a/m1",
        prompt_tokens=100,
        completion_tokens=50,
        cost_usd=0.0 if hit else cost,
        cache_hit=hit,
    )


@needs_postgres
async def test_postgres_ledger_aggregates(ledger: PostgresLedger) -> None:
    await ledger.record(record("alice", "search", 0.01), original_cost=0.01)
    await ledger.record(record("alice", "search", 0.01, hit=True), original_cost=0.01)
    await ledger.record(record("bob", "chat", 0.02), original_cost=0.02)

    by_feature = await ledger.totals("feature")
    search = by_feature["search"]
    assert (search.requests, search.cache_hits) == (2, 1)
    assert (search.prompt_tokens, search.completion_tokens) == (100, 50)
    assert search.cost_usd == pytest.approx(0.01)
    assert search.saved_usd == pytest.approx(0.01)
    assert set(await ledger.totals("user")) == {"alice", "bob"}


@needs_postgres
async def test_a_ledger_from_before_the_prompt_cache_is_extended(ledger: PostgresLedger) -> None:
    pool = await ledger._ready()
    async with pool.connection() as conn:
        for column in ("cached_tokens", "cache_write_tokens", "prompt_cache_saved_usd"):
            await conn.execute(f"ALTER TABLE usage_events DROP COLUMN {column}")
        await conn.execute(
            "INSERT INTO usage_events (client, feature, route, target, prompt_tokens,"
            " completion_tokens, cost_usd, original_cost_usd, cache_hit)"
            " VALUES ('alice', 'search', 'fast', 'a/m1', 100, 50, 0.01, 0.01, false)"
        )
    newer = [PostgresLedger(DATABASE_URL or "") for _ in range(3)]
    await asyncio.gather(*(n.totals("user") for n in newer))  # Several start at once.
    old = (await newer[0].totals("user"))["alice"]
    assert (old.cached_tokens, old.prompt_cache_saved_usd) == (None, None)
    told = replace(
        record("alice", "search", 0.01),
        cached_tokens=60,
        cache_write_tokens=0,
        prompt_cache_saved_usd=-0.001,
    )
    await newer[1].record(told, original_cost=0.01)
    both = (await newer[2].totals("user"))["alice"]
    assert (both.prompt_tokens, both.prompt_tokens_with_cache_report) == (200, 100)
    assert (both.cached_tokens, both.cache_write_tokens) == (60, 0)
    assert both.prompt_cache_saved_usd == pytest.approx(-0.001)
    for n in newer:
        await n.aclose()


@needs_postgres
async def test_postgres_ledger_scopes_to_one_client(ledger: PostgresLedger) -> None:
    await ledger.record(record("alice", "search", 0.01), original_cost=0.01)
    await ledger.record(record("bob", "chat", 0.02), original_cost=0.02)
    assert set(await ledger.totals("feature", user="alice")) == {"search"}
    assert set(await ledger.totals("user", user="bob")) == {"bob"}
    assert await ledger.totals("user", user="nobody") == {}


@needs_postgres
async def test_postgres_ledger_rejects_unknown_grouping(ledger: PostgresLedger) -> None:
    with pytest.raises(ValueError):
        await ledger.totals("cost_usd; DROP TABLE usage_events")


@needs_postgres
async def test_postgres_ledger_survives_a_new_instance(ledger: PostgresLedger) -> None:
    await ledger.record(record("alice", "search", 0.01), original_cost=0.01)
    fresh = PostgresLedger(DATABASE_URL or "")  # A cold serverless instance.
    assert (await fresh.totals("user"))["alice"].requests == 1
    await fresh.aclose()


@needs_redis
async def test_redis_counters_are_shared_and_expire(redis_client: Any, prefix: str) -> None:
    from switchyard.limits import RedisCounters

    one = RedisCounters(redis_client, prefix=prefix, namespace="limits")
    two = RedisCounters(redis_client, prefix=prefix, namespace="limits")  # A second instance.
    assert await one.incr("ip:1.1.1.1:1", 1) == 1
    assert await two.incr("ip:1.1.1.1:1", 1) == 2
    assert await one.add("spend:20261209", 0.25, 60) == pytest.approx(0.25)
    assert await two.add("spend:20261209", 0.5, 60) == pytest.approx(0.75)
    await asyncio.sleep(1.1)
    assert await one.get("ip:1.1.1.1:1") == 0
