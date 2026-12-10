"""Counters for rate limits and spend caps, and per-client limits built on them.

Fixed windows: a counter key per minute (or per UTC day) that expires on its own. In Redis the
counts are shared by every instance, which is what makes a limit a limit on serverless.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

from switchyard.config import ClientLimit
from switchyard.engine import GatewayError

log = logging.getLogger("switchyard.limits")


class Counters(Protocol):
    async def incr(self, key: str, ttl_s: int) -> int: ...
    async def add(self, key: str, amount: float, ttl_s: int) -> float: ...
    async def get(self, key: str) -> float: ...


class MemoryCounters:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._values: dict[str, tuple[float, float]] = {}  # key -> (value, expires_at)

    async def get(self, key: str) -> float:
        value, expires_at = self._values.get(key, (0.0, 0.0))
        return value if self._clock() < expires_at else 0.0

    async def add(self, key: str, amount: float, ttl_s: int) -> float:
        value = await self.get(key) + amount
        expires_at = self._values.get(key, (0.0, 0.0))[1]
        if self._clock() >= expires_at:
            expires_at = self._clock() + ttl_s
        self._values[key] = (value, expires_at)
        return value

    async def incr(self, key: str, ttl_s: int) -> int:
        return int(await self.add(key, 1, ttl_s))


class RedisCounters:
    def __init__(self, client: Any, *, prefix: str, namespace: str) -> None:
        self._redis = client
        self._prefix = f"{prefix}:{namespace}:"

    async def get(self, key: str) -> float:
        raw = await self._redis.get(self._prefix + key)
        return float(raw or 0)

    async def add(self, key: str, amount: float, ttl_s: int) -> float:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incrbyfloat(self._prefix + key, amount)
            pipe.expire(self._prefix + key, ttl_s, nx=True)
            value, _ = await pipe.execute()
        return float(value)

    async def incr(self, key: str, ttl_s: int) -> int:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(self._prefix + key)
            pipe.expire(self._prefix + key, ttl_s, nx=True)
            value, _ = await pipe.execute()
        return int(value)


class ClientLimiter:
    """Per-client request rate and daily budget, from `auth.client_limits` (ADR 0006)."""

    def __init__(
        self,
        limits: dict[str, ClientLimit],
        counters: Counters,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._limits = limits
        self._counters = counters
        self._clock = clock

    def _day(self) -> str:
        return dt.datetime.fromtimestamp(self._clock(), dt.UTC).strftime("%Y%m%d")

    async def admit(self, client: str | None) -> None:
        limit = self._limits.get(client or "")
        if limit is None:
            return
        if limit.daily_budget_usd is not None:
            spent = await self._counters.get(f"{client}:spend:{self._day()}")
            if spent >= limit.daily_budget_usd:
                raise GatewayError(
                    429,
                    f"client {client!r} has used its daily budget of "
                    f"${limit.daily_budget_usd:g}; it resets at 00:00 UTC",
                    code="client_budget_exhausted",
                )
        if limit.per_minute is not None:
            minute = int(self._clock() // 60)
            count = await self._counters.incr(f"{client}:rpm:{minute}", 120)
            if count > limit.per_minute:
                raise GatewayError(
                    429,
                    f"client {client!r} is limited to {limit.per_minute} requests a minute",
                    code="client_rate_limited",
                )

    async def charge(self, client: str | None, cost_usd: float) -> None:
        """Record spend after a completion. Never raises: the completion is already paid for, and
        failing the response would make the client retry and pay again."""
        limit = self._limits.get(client or "")
        if limit is None or limit.daily_budget_usd is None or cost_usd <= 0:
            return
        try:
            await self._counters.add(f"{client}:spend:{self._day()}", cost_usd, 2 * 86400)
        except Exception:
            log.exception("could not record $%.6f of spend for %s", cost_usd, client)
