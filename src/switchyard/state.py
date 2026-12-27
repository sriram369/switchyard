"""Shared state for serverless and multi-replica deployments: Redis for the cache and circuit
breakers, Postgres for the cost ledger. See DESIGN.md section 5 for why each store was chosen and
how each one's failures are handled."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from switchyard.accounting import Ledger, MemoryLedger, UsageRecord, UsageTotals
from switchyard.cache import Cache, MemoryCache
from switchyard.config import GatewayConfig
from switchyard.resilience import BreakerStore, MemoryBreakerStore

log = logging.getLogger("switchyard.state")

GROUP_COLUMNS = ("user", "feature", "route", "target")


class StateConfigError(RuntimeError):
    pass


# --- Redis --------------------------------------------------------------------------------------


class RedisCache:
    """A cache error is a miss, never a failed request: the cache is only an optimization."""

    def __init__(self, client: Any, *, prefix: str, ttl_s: float) -> None:
        self._redis = client
        self._prefix = f"{prefix}:cache:"
        self._ttl_ms = int(ttl_s * 1000)

    async def get(self, key: str) -> dict[str, Any] | None:
        try:
            raw = await self._redis.get(self._prefix + key)
        except Exception:
            log.exception("cache read failed; treating as a miss")
            return None
        return None if raw is None else dict(json.loads(raw))

    async def set(self, key: str, value: dict[str, Any]) -> None:
        try:
            await self._redis.set(self._prefix + key, json.dumps(value), px=self._ttl_ms)
        except Exception:
            log.exception("cache write failed; continuing without caching")


class RedisBreakerStore:
    """Breaker state shared by every instance. Key expiry is the reset timer, so no instance has
    to be running for a circuit to move from open to half-open."""

    def __init__(self, client: Any, *, prefix: str) -> None:
        self._redis = client
        self._prefix = f"{prefix}:cb:"

    def _k(self, key: str, part: str) -> str:
        return f"{self._prefix}{key}:{part}"

    async def snapshot(self, key: str) -> tuple[bool, int]:
        is_open, fails = await self._redis.mget(self._k(key, "open"), self._k(key, "fails"))
        return is_open is not None, int(fails or 0)

    async def add_failure(self, key: str, ttl_s: float) -> int:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(self._k(key, "fails"))
            pipe.pexpire(self._k(key, "fails"), int(ttl_s * 1000))
            count, _ = await pipe.execute()
        return int(count)

    async def open(self, key: str, ttl_s: float) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(self._k(key, "open"), "1", px=int(ttl_s * 1000))
            pipe.delete(self._k(key, "probe"))
            await pipe.execute()

    async def acquire_probe(self, key: str, ttl_s: float) -> bool:
        return bool(
            await self._redis.set(self._k(key, "probe"), "1", nx=True, px=int(ttl_s * 1000))
        )

    async def release_probe(self, key: str) -> None:
        await self._redis.delete(self._k(key, "probe"))

    async def reset(self, key: str) -> None:
        await self._redis.delete(self._k(key, "fails"), self._k(key, "open"), self._k(key, "probe"))


# --- Postgres -----------------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_events (
    id                bigserial PRIMARY KEY,
    created_at        timestamptz NOT NULL DEFAULT now(),
    client            text NOT NULL,
    feature           text NOT NULL,
    route             text NOT NULL,
    target            text NOT NULL,
    prompt_tokens     integer NOT NULL,
    completion_tokens integer NOT NULL,
    cost_usd          numeric(14, 8) NOT NULL,
    original_cost_usd numeric(14, 8) NOT NULL,
    cache_hit         boolean NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_events_created_at ON usage_events (created_at);
"""
# Added later. ALTER TABLE waits for every running query, even if it has nothing to do, so it runs
# only when a column is missing.
_HAS_PROMPT_CACHE = """
SELECT count(*) = 3 FROM pg_attribute WHERE attrelid = 'usage_events'::regclass
    AND attname IN ('cached_tokens', 'cache_write_tokens', 'prompt_cache_saved_usd');
"""
_ADD_PROMPT_CACHE = """
ALTER TABLE usage_events
    ADD COLUMN IF NOT EXISTS cached_tokens integer,
    ADD COLUMN IF NOT EXISTS cache_write_tokens integer,
    ADD COLUMN IF NOT EXISTS prompt_cache_saved_usd numeric(14, 8);
"""

# "user" is reserved in SQL, so the column is "client"; the API keeps the word "user".
_COLUMN = {"user": "client", "feature": "feature", "route": "route", "target": "target"}


class PostgresLedger:
    """Durable spend records. One row per request, aggregated at read time. Opens lazily, because
    a serverless function may never get a startup hook."""

    def __init__(self, dsn: str, *, max_size: int = 5) -> None:
        self._dsn = dsn
        self._max_size = max_size
        self._pool: Any = None
        self._lock = asyncio.Lock()

    async def _ready(self) -> Any:
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is None:
                from psycopg_pool import AsyncConnectionPool

                pool = AsyncConnectionPool(
                    self._dsn, min_size=1, max_size=self._max_size, open=False
                )
                await pool.open(wait=True, timeout=10)
                async with pool.connection() as conn:
                    await conn.execute(_SCHEMA)
                    row = await (await conn.execute(_HAS_PROMPT_CACHE)).fetchone()
                if row is None or not row[0]:
                    # In its own transaction. After the query above, two gateways that start
                    # together would each wait for the other's lock.
                    async with pool.connection() as conn:
                        await conn.execute(_ADD_PROMPT_CACHE)
                self._pool = pool
        return self._pool

    async def record(self, record: UsageRecord, *, original_cost: float) -> None:
        pool = await self._ready()
        async with pool.connection() as conn:
            await conn.execute(
                "INSERT INTO usage_events (client, feature, route, target, prompt_tokens,"
                " completion_tokens, cost_usd, original_cost_usd, cache_hit, cached_tokens,"
                " cache_write_tokens, prompt_cache_saved_usd)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    record.user,
                    record.feature,
                    record.route,
                    record.target,
                    record.prompt_tokens,
                    record.completion_tokens,
                    record.cost_usd,
                    original_cost,
                    record.cache_hit,
                    record.cached_tokens,
                    record.cache_write_tokens,
                    record.prompt_cache_saved_usd,
                ),
            )

    async def totals(self, group_by: str, *, user: str | None = None) -> dict[str, UsageTotals]:
        if group_by not in _COLUMN:
            raise ValueError(f"group_by must be one of {sorted(_COLUMN)}")
        column = _COLUMN[group_by]  # Whitelisted above, so safe to interpolate.
        pool = await self._ready()
        async with pool.connection() as conn:
            cursor = await conn.execute(
                f"SELECT {column}, count(*),"
                " count(*) FILTER (WHERE cache_hit),"
                " coalesce(sum(prompt_tokens) FILTER (WHERE NOT cache_hit), 0),"
                " coalesce(sum(completion_tokens) FILTER (WHERE NOT cache_hit), 0),"
                " coalesce(sum(cost_usd), 0),"
                " coalesce(sum(original_cost_usd) FILTER (WHERE cache_hit), 0),"
                " sum(cached_tokens), sum(cache_write_tokens), sum(prompt_cache_saved_usd),"
                " coalesce(sum(prompt_tokens) FILTER (WHERE cached_tokens IS NOT NULL), 0)"
                " FROM usage_events WHERE (%s::text IS NULL OR client = %s)"
                f" GROUP BY {column}",
                (user, user),
            )
            rows = await cursor.fetchall()
        return {
            name: UsageTotals(
                requests=int(requests),
                cache_hits=int(hits),
                prompt_tokens=int(prompt),
                completion_tokens=int(completion),
                cost_usd=float(cost),
                saved_usd=float(saved),
                cached_tokens=None if read is None else int(read),
                cache_write_tokens=None if written is None else int(written),
                prompt_cache_saved_usd=None if cached_usd is None else float(cached_usd),
                prompt_tokens_with_cache_report=int(reported),
            )
            for name, requests, hits, prompt, completion, cost, saved, *cached in rows
            for read, written, cached_usd, reported in [cached]
        }

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()


# --- selection ----------------------------------------------------------------------------------


@dataclass
class State:
    cache: Cache
    breakers: BreakerStore
    ledger: Ledger
    description: str
    redis: Any = None

    async def aclose(self) -> None:
        closer = getattr(self.ledger, "aclose", None)
        if closer is not None:
            await closer()
        if self.redis is not None:
            await self.redis.aclose()


def build_state(config: GatewayConfig, environ: Mapping[str, str] | None = None) -> State:
    env = os.environ if environ is None else environ
    redis_url = env.get(config.state.redis_url_env)
    database_url = env.get(config.state.database_url_env)

    if config.state.require_shared and not (redis_url and database_url):
        missing = [
            name
            for name, value in (
                (config.state.redis_url_env, redis_url),
                (config.state.database_url_env, database_url),
            )
            if not value
        ]
        raise StateConfigError(
            f"state.require_shared is true but {', '.join(missing)} is not set; "
            "in-memory state is per-instance and wrong on serverless (DESIGN.md section 5)"
        )

    prefix = config.state.key_prefix
    redis_client: Any = None
    if redis_url:
        import redis.asyncio as redis

        redis_client = redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2)
        cache: Cache = RedisCache(redis_client, prefix=prefix, ttl_s=config.cache.ttl_s)
        breakers: BreakerStore = RedisBreakerStore(redis_client, prefix=prefix)
    else:
        cache = MemoryCache(max_entries=config.cache.max_entries, ttl_s=config.cache.ttl_s)
        breakers = MemoryBreakerStore()

    ledger: Ledger = PostgresLedger(database_url) if database_url else MemoryLedger()
    description = (
        f"cache+breakers={'redis' if redis_client else 'memory'}, "
        f"ledger={'postgres' if database_url else 'memory'}"
    )
    return State(cache, breakers, ledger, description, redis_client)
