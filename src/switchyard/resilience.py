"""Circuit breakers and backoff.

The breaker algorithm is written once against `BreakerStore`, so it behaves identically in one
process (memory) and across many serverless instances (Redis). See DESIGN.md section 5.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from enum import Enum
from typing import Protocol

log = logging.getLogger("switchyard.breaker")


class BreakerState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class BreakerStore(Protocol):
    """Three facts per target: a failure counter, an "open" flag whose expiry is the reset timer,
    and a half-open probe slot."""

    async def snapshot(self, key: str) -> tuple[bool, int]:
        """Return (is_open, consecutive_failures)."""
        ...

    async def add_failure(self, key: str, ttl_s: float) -> int: ...
    async def open(self, key: str, ttl_s: float) -> None: ...
    async def acquire_probe(self, key: str, ttl_s: float) -> bool: ...
    async def release_probe(self, key: str) -> None: ...
    async def reset(self, key: str) -> None: ...


class MemoryBreakerStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._expiring: dict[str, float] = {}  # key -> expires_at, for "open" and "probe"
        self._fails: dict[str, tuple[int, float]] = {}  # key -> (count, expires_at)

    def _live(self, key: str) -> bool:
        expires_at = self._expiring.get(key)
        if expires_at is None:
            return False
        if self._clock() >= expires_at:
            del self._expiring[key]
            return False
        return True

    async def snapshot(self, key: str) -> tuple[bool, int]:
        count, expires_at = self._fails.get(key, (0, 0.0))
        if count and self._clock() >= expires_at:
            del self._fails[key]
            count = 0
        return self._live(f"{key}:open"), count

    async def add_failure(self, key: str, ttl_s: float) -> int:
        _, count = await self.snapshot(key)
        self._fails[key] = (count + 1, self._clock() + ttl_s)
        return count + 1

    async def open(self, key: str, ttl_s: float) -> None:
        self._expiring[f"{key}:open"] = self._clock() + ttl_s
        self._expiring.pop(f"{key}:probe", None)

    async def acquire_probe(self, key: str, ttl_s: float) -> bool:
        if self._live(f"{key}:probe"):
            return False
        self._expiring[f"{key}:probe"] = self._clock() + ttl_s
        return True

    async def release_probe(self, key: str) -> None:
        self._expiring.pop(f"{key}:probe", None)

    async def reset(self, key: str) -> None:
        self._fails.pop(key, None)
        self._expiring.pop(f"{key}:open", None)
        self._expiring.pop(f"{key}:probe", None)


class CircuitBreaker:
    """Stops sending traffic to a target that keeps failing.

    After `failure_threshold` consecutive failures the circuit opens and calls are skipped, so a
    dead target costs nothing instead of a timeout per request. When the open window expires,
    exactly one probe is let through: success closes the circuit, failure reopens it.

    State is derived from the store: open flag present -> OPEN; else failures >= threshold ->
    HALF_OPEN; else CLOSED. A store error fails open: a broken breaker must never block traffic.
    """

    def __init__(
        self,
        store: BreakerStore,
        key: str,
        *,
        failure_threshold: int,
        reset_after_s: float,
        probe_timeout_s: float,
    ) -> None:
        self._store = store
        self._key = key
        self._threshold = failure_threshold
        self._reset_after = reset_after_s
        self._probe_timeout = probe_timeout_s
        # Failures are "consecutive" within an activity window; it must outlive the open window
        # or a circuit would skip HALF_OPEN and close without a probe.
        self._fail_ttl = reset_after_s * 4 + 60

    async def state(self) -> BreakerState:
        is_open, failures = await self._store.snapshot(self._key)
        if is_open:
            return BreakerState.OPEN
        if failures >= self._threshold:
            return BreakerState.HALF_OPEN
        return BreakerState.CLOSED

    async def allow(self) -> bool:
        try:
            state = await self.state()
            if state is BreakerState.CLOSED:
                return True
            if state is BreakerState.HALF_OPEN:
                return await self._store.acquire_probe(self._key, self._probe_timeout)
            return False
        except Exception:
            log.exception("breaker store unavailable for %s; allowing the call", self._key)
            return True

    async def record_success(self) -> None:
        try:
            await self._store.reset(self._key)
        except Exception:
            log.exception("breaker store unavailable for %s", self._key)

    async def record_stream_success(self) -> None:
        """A stream can run for minutes. If the circuit opened in the meantime, newer requests
        failed, and this old success must not close it."""
        try:
            is_open, _ = await self._store.snapshot(self._key)
            if not is_open:
                await self._store.reset(self._key)
        except Exception:
            log.exception("breaker store unavailable for %s", self._key)

    async def record_failure(self) -> None:
        try:
            failures = await self._store.add_failure(self._key, self._fail_ttl)
            if (
                failures >= self._threshold
            ):  # Covers both reaching the threshold and a failed probe.
                await self._store.open(self._key, self._reset_after)
        except Exception:
            log.exception("breaker store unavailable for %s", self._key)

    async def release_probe(self) -> None:
        """Give back a probe slot that ended without a health verdict (e.g. a rejected 4xx)."""
        try:
            await self._store.release_probe(self._key)
        except Exception:
            log.exception("breaker store unavailable for %s", self._key)


def backoff_delay(attempt: int, *, base_s: float, max_s: float, rng: random.Random) -> float:
    """Full-jitter exponential backoff: uniform in [0, min(max, base * 2**attempt)]."""
    return rng.uniform(0.0, min(max_s, base_s * (2**attempt)))
