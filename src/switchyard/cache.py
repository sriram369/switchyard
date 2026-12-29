"""Exact-match response cache.

Only deterministic requests are cached by default (temperature 0), because returning a stored
answer to a temperature-1 request silently changes what the caller asked for. Callers can force
or bypass caching per request.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import Callable
from copy import deepcopy
from enum import Enum
from typing import Any, Protocol

# Fields that don't change what the model returns. The second line is about the prompt cache.
_NON_SEMANTIC_FIELDS = frozenset(
    {
        *("user", "stream", "stream_options", "metadata", "model"),
        *("session_id", "cache_control", "prompt_cache_key", "prompt_cache_options"),
    }
)


class CacheMode(Enum):
    AUTO = "auto"  # Cache only deterministic requests.
    FORCE = "force"  # Cache regardless of temperature.
    BYPASS = "bypass"  # Neither read nor write.

    @classmethod
    def parse(cls, raw: str | None) -> CacheMode:
        if raw is None or raw == "":
            return cls.AUTO
        try:
            return cls(raw.lower())
        except ValueError:
            raise ValueError(f"cache mode must be auto, force or bypass, got {raw!r}") from None


def is_cacheable(payload: dict[str, Any], mode: CacheMode) -> bool:
    if mode is CacheMode.BYPASS:
        return False
    if mode is CacheMode.FORCE:
        return True
    return payload.get("temperature") == 0 and payload.get("n", 1) == 1


def cache_key(route: str, payload: dict[str, Any]) -> str:
    semantic = {k: v for k, v in payload.items() if k not in _NON_SEMANTIC_FIELDS}
    canonical = json.dumps(
        {"route": route, "request": semantic}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cache(Protocol):
    async def get(self, key: str) -> dict[str, Any] | None: ...
    async def set(self, key: str, value: dict[str, Any]) -> None: ...


class MemoryCache:
    """LRU with TTL. Per-process; use a shared backend when running several replicas."""

    def __init__(
        self, *, max_entries: int, ttl_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._max = max_entries
        self._ttl = ttl_s
        self._clock = clock
        self._entries: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    async def get(self, key: str) -> dict[str, Any] | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if self._clock() >= expires_at:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return deepcopy(value)

    async def set(self, key: str, value: dict[str, Any]) -> None:
        self._entries[key] = (self._clock() + self._ttl, deepcopy(value))
        self._entries.move_to_end(key)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)

    def __len__(self) -> int:
        return len(self._entries)
