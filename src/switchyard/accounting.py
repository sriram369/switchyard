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


class Ledger(Protocol):
    async def record(self, record: UsageRecord, *, original_cost: float) -> None: ...
    async def totals(self, group_by: str) -> dict[str, UsageTotals]: ...


@dataclass
class MemoryLedger:
    _by: dict[str, defaultdict[str, UsageTotals]] = field(
        default_factory=lambda: {
            key: defaultdict(UsageTotals) for key in ("user", "feature", "route", "target")
        }
    )

    async def record(self, record: UsageRecord, *, original_cost: float) -> None:
        for key, groups in self._by.items():
            groups[getattr(record, key)].add(record, original_cost=original_cost)

    async def totals(self, group_by: str) -> dict[str, UsageTotals]:
        if group_by not in self._by:
            raise ValueError(f"group_by must be one of {sorted(self._by)}")
        return dict(self._by[group_by])
