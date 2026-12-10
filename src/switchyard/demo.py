"""The website's live demo: real requests through the real engine, for anonymous visitors.

Protection, from cheapest check to most expensive:
  1. Prompt length and max_tokens caps, so one request has a bounded cost.
  2. A per-IP and a global per-minute limit (fixed windows in Redis, so they hold across
     serverless instances).
  3. A daily spend cap, checked before each call and charged with the provider-billed cost after.
     Concurrent requests can overshoot it by at most (in-flight requests x one request's cost).
  4. The OpenRouter key's own monthly limit, as the last backstop outside this code.
"""

from __future__ import annotations

import datetime as dt
import secrets
import time
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from switchyard.cache import CacheMode
from switchyard.config import DemoConfig
from switchyard.engine import Attempt, Engine, GatewayError, RequestContext
from switchyard.limits import Counters


class DemoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1)
    route: Literal["auto", "fast", "smart"] = "auto"
    simulate_outage: bool = False
    use_cache: bool = True


# One id per process. On serverless each warm instance has its own, so the site can show which
# instance answered: with in-memory state, a cache hit only happens on the instance that stored it.
INSTANCE_ID = secrets.token_hex(3)


class Demo:
    def __init__(
        self,
        config: DemoConfig,
        engine: Engine,
        counters: Counters,
        clock: Callable[[], float] = time.time,
        *,
        state: str = "memory",
    ) -> None:
        self.config = config
        self.engine = engine
        self.counters = counters
        self._clock = clock
        self.state = state

    def _day(self) -> str:
        return dt.datetime.fromtimestamp(self._clock(), dt.UTC).strftime("%Y%m%d")

    def _minute(self) -> int:
        return int(self._clock() // 60)

    async def chat(self, request: DemoRequest, ip: str) -> dict[str, Any]:
        cfg = self.config
        if len(request.prompt) > cfg.max_prompt_chars:
            raise GatewayError(
                400,
                f"prompt is limited to {cfg.max_prompt_chars} characters",
                code="invalid_request",
            )
        if request.route not in cfg.routes:
            raise GatewayError(
                400, f"route must be one of {list(cfg.routes)}", code="invalid_request"
            )

        day = self._day()
        spent = await self.counters.get(f"spend:{day}")
        if spent >= cfg.daily_budget_usd:
            raise GatewayError(
                503,
                f"the demo's daily budget of ${cfg.daily_budget_usd:g} is used up; "
                "it resets at 00:00 UTC",
                code="demo_budget_exhausted",
            )
        minute = self._minute()
        per_ip = await self.counters.incr(f"ip:{ip}:{minute}", 120)
        if per_ip > cfg.per_ip_per_minute:
            raise GatewayError(
                429, f"limit is {cfg.per_ip_per_minute} requests a minute", code="rate_limited"
            )
        if await self.counters.incr(f"global:{minute}", 120) > cfg.global_per_minute:
            raise GatewayError(429, "the demo is busy; try again in a minute", code="rate_limited")

        payload: dict[str, Any] = {
            **cfg.extra_params,
            "model": request.route,
            "messages": [{"role": "user", "content": request.prompt}],
            "max_tokens": cfg.max_tokens,
            "temperature": 0,
        }
        ctx = RequestContext(
            user="demo",
            feature="live-demo",
            cache_mode=CacheMode.FORCE if request.use_cache else CacheMode.BYPASS,
            inject_primary_failure=request.simulate_outage,
        )
        started = time.perf_counter()
        completion = await self.engine.complete(payload, ctx)
        latency_ms = round((time.perf_counter() - started) * 1000, 1)

        ttl = 2 * 86400
        spent = await self.counters.add(f"spend:{day}", completion.cost_usd, ttl)
        await self.counters.incr(f"requests:{day}", ttl)
        if completion.cache == "hit":
            await self.counters.incr(f"hits:{day}", ttl)

        choices = completion.body.get("choices") or [{}]
        reply = (choices[0].get("message") or {}).get("content") or ""
        return {
            "request_id": completion.body.get("id", ""),
            "reply": reply,
            "route": completion.decision.route,
            "route_reason": completion.decision.reason,
            "target": completion.target,
            "attempts": attempts_json(completion.attempts),
            "cache": completion.cache,
            "cost_usd": completion.cost_usd,
            "cost_source": completion.cost_source,
            "latency_ms": latency_ms,
            "instance": INSTANCE_ID,
            "state": self.state,
            "budget": {
                "spent_today_usd": round(spent, 6),
                "cap_usd": cfg.daily_budget_usd,
                "requests_left_this_minute": max(0, cfg.per_ip_per_minute - per_ip),
            },
        }

    async def stats(self) -> dict[str, Any]:
        day = self._day()
        return {
            "requests_today": int(await self.counters.get(f"requests:{day}")),
            "cache_hits_today": int(await self.counters.get(f"hits:{day}")),
            "spent_today_usd": round(await self.counters.get(f"spend:{day}"), 6),
            "cap_usd": self.config.daily_budget_usd,
            "routes": list(self.config.routes),
            "instance": INSTANCE_ID,
            "state": self.state,
        }


def attempts_json(attempts: tuple[Attempt, ...]) -> list[dict[str, Any]]:
    return [
        {
            "target": a.target,
            "outcome": a.outcome,
            "status": a.status,
            "latency_ms": a.latency_ms,
            "error": a.error,
        }
        for a in attempts
    ]


def client_ip(forwarded_for: str | None, peer: str | None, *, trust_forwarded: bool) -> str:
    """The TCP peer, unless a trusted proxy (Vercel) sets X-Forwarded-For and drops any value the
    client sent; then its first entry is the real client."""
    if trust_forwarded and forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return peer or "unknown"
