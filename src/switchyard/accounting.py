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


def request_cost_usd(target: Target, usage: Usage, body: dict[str, Any]) -> tuple[float, str]:
    """Return (cost, source). Prefer the provider's billed cost (OpenRouter reports it) over our
    price table, since providers can apply discounts, caching credits or price changes."""
    reported = (body.get("usage") or {}).get("cost")
    if isinstance(reported, int | float) and not isinstance(reported, bool) and reported >= 0:
        return float(reported), "provider"
    estimated = (
        usage.prompt_tokens * target.input_per_mtok
        + usage.completion_tokens * target.output_per_mtok
    ) / 1_000_000
    return estimated, "price_table"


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


@dataclass
class UsageTotals:
    requests: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    saved_usd: float = 0.0  # What cache hits would have cost.

    def add(self, record: UsageRecord, *, original_cost: float) -> None:
        self.requests += 1
        if record.cache_hit:
            self.cache_hits += 1
            self.saved_usd += original_cost
        else:
            self.prompt_tokens += record.prompt_tokens
            self.completion_tokens += record.completion_tokens
            self.cost_usd += record.cost_usd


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
