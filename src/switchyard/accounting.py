"""What each request cost, and who spent it.

Spend is attributed to a (user, feature) pair so a team can answer "which feature costs the most"
and not just "what did we spend".
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Protocol

from switchyard.config import Target
from switchyard.providers.base import Usage


def request_cost_usd(
    target: Target, usage: Usage, body: dict[str, Any], *, long_cache: bool = False
) -> tuple[float, str]:
    """Return (cost, source). Prefer the provider's billed cost (OpenRouter reports it) over our
    price table, since providers can apply discounts or price changes. `long_cache`: the app asked
    for the longer lifetime in the prompt cache."""
    reported = (body.get("usage") or {}).get("cost")
    if isinstance(reported, int | float) and not isinstance(reported, bool) and reported >= 0:
        return float(reported), "provider"
    prices = target.prices(usage.prompt_tokens)
    full_price = (
        usage.prompt_tokens * prices.input_per_mtok
        + usage.completion_tokens * prices.output_per_mtok
    ) / 1_000_000
    return full_price - prompt_cache_saving_usd(target, usage, long_cache=long_cache), "price_table"


def prompt_cache_saving_usd(target: Target, usage: Usage, *, long_cache: bool = False) -> float:
    """What the prompt cache took off the price of the input. Below zero if writing to it cost more
    than reading from it saved, which is normal for the first request of a conversation."""
    prices = target.prices(usage.prompt_tokens)
    price = prices.input_per_mtok
    read = min(usage.cached_tokens or 0, usage.prompt_tokens)
    written = min(usage.cache_write_tokens or 0, usage.prompt_tokens - read)
    read_price = _or(prices.cache_read_per_mtok, price)
    write_price = _or(prices.cache_write_per_mtok, price)
    if long_cache:
        write_price = _or(prices.cache_write_long_per_mtok, write_price)
    return (read * (price - read_price) - written * (write_price - price)) / 1_000_000


def _or(price: float | None, otherwise: float) -> float:
    return otherwise if price is None else price


def estimated_usage(payload: dict[str, Any], body: dict[str, Any]) -> Usage:
    """A rough count for a stream that ended before its token counts arrived: about four characters
    per token. It is better than nothing: a request counted as free would get around a budget."""
    asked = [payload.get("messages"), payload.get("tools")]
    said = [choice.get("message") for choice in body.get("choices") or []]
    return Usage(_characters(asked) // 4, _characters(said) // 4)


def _characters(value: Any) -> int:
    if isinstance(value, dict):
        return sum(_characters(v) for v in value.values())
    if isinstance(value, list):
        return sum(map(_characters, value))
    # A long text without a single space is a picture or a sound, not words.
    is_text = isinstance(value, str) and (len(value) < 2000 or " " in value[:2000])
    return len(value) if is_text else 0


@dataclass(frozen=True)
class UsageRecord:
    user: str
    feature: str
    route: str
    target: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    cache_hit: bool
    # From the provider's prompt cache. None: the provider didn't say.
    cached_tokens: int | None = None
    cache_write_tokens: int | None = None
    prompt_cache_saved_usd: float | None = None


@dataclass
class UsageTotals:
    requests: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    saved_usd: float = 0.0  # What cache hits would have cost.
    # The provider's prompt cache. None: no provider has said anything about it.
    cached_tokens: int | None = None
    cache_write_tokens: int | None = None
    prompt_cache_saved_usd: float | None = None
    # The part of `prompt_tokens` that `cached_tokens` is about.
    prompt_tokens_with_cache_report: int = 0

    def add(self, record: UsageRecord, *, original_cost: float) -> None:
        if record.cache_hit:
            self.merge(UsageTotals(requests=1, cache_hits=1, saved_usd=original_cost))
            return
        reported = record.cached_tokens is not None
        self.merge(
            UsageTotals(
                requests=1,
                prompt_tokens=record.prompt_tokens,
                completion_tokens=record.completion_tokens,
                cost_usd=record.cost_usd,
                cached_tokens=record.cached_tokens,
                cache_write_tokens=record.cache_write_tokens,
                prompt_cache_saved_usd=record.prompt_cache_saved_usd,
                prompt_tokens_with_cache_report=record.prompt_tokens if reported else 0,
            )
        )

    def merge(self, more: UsageTotals) -> None:
        for name, value in vars(more).items():
            if value is not None:
                setattr(self, name, (getattr(self, name) or 0) + value)


GROUPINGS = ("user", "feature", "route", "target")


class Ledger(Protocol):
    async def record(self, record: UsageRecord, *, original_cost: float) -> None: ...

    async def totals(self, group_by: str, *, user: str | None = None) -> dict[str, UsageTotals]:
        """Aggregate by `group_by`; with `user`, only that client's requests."""
        ...


def _groups() -> dict[str, defaultdict[str, UsageTotals]]:
    return {key: defaultdict(UsageTotals) for key in GROUPINGS}


@dataclass
class MemoryLedger:
    _all: dict[str, defaultdict[str, UsageTotals]] = field(default_factory=_groups)
    _by_user: defaultdict[str, dict[str, defaultdict[str, UsageTotals]]] = field(
        default_factory=lambda: defaultdict(_groups)
    )

    async def record(self, record: UsageRecord, *, original_cost: float) -> None:
        for scope in (self._all, self._by_user[record.user]):
            for key, groups in scope.items():
                groups[getattr(record, key)].add(record, original_cost=original_cost)

    async def totals(self, group_by: str, *, user: str | None = None) -> dict[str, UsageTotals]:
        if group_by not in GROUPINGS:
            raise ValueError(f"group_by must be one of {list(GROUPINGS)}")
        scope = self._all if user is None else self._by_user.get(user, _groups())
        return dict(scope[group_by])
