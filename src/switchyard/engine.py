"""The request path: route, cache, try targets with retry and failover, account, cache again."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

from switchyard.accounting import Ledger, UsageRecord, request_cost_usd
from switchyard.cache import Cache, CacheMode, cache_key, is_cacheable
from switchyard.claims.guard import ClaimReport, ExtraCallFailed, VerifyMode, guarded
from switchyard.config import GatewayConfig, Target
from switchyard.providers.base import ChatResult, Disposition, Provider, ProviderError
from switchyard.resilience import BreakerStore, CircuitBreaker, MemoryBreakerStore, backoff_delay
from switchyard.router import RouteDecision, UnknownModelError, choose_route
from switchyard.telemetry import request_id, tracer

CacheStatus = Literal["hit", "miss", "skip"]

log = logging.getLogger("switchyard.engine")


@dataclass(frozen=True)
class RequestContext:
    user: str = "anonymous"
    feature: str = "default"
    cache_mode: CacheMode = CacheMode.AUTO
    verify: VerifyMode = VerifyMode.OFF


@dataclass(frozen=True)
class Attempt:
    target: str
    outcome: Literal["ok", "error", "circuit_open"]
    status: int | None = None
    error: str | None = None
    latency_ms: float = 0.0


@dataclass(frozen=True)
class Completion:
    body: dict[str, Any]
    decision: RouteDecision
    target: str
    attempts: tuple[Attempt, ...]
    cache: CacheStatus
    cost_usd: float
    cost_source: str
    claim: ClaimReport | None = None  # Only when the request asked for the claim check.


class GatewayError(Exception):
    def __init__(
        self, status: int, message: str, *, code: str, attempts: tuple[Attempt, ...] = ()
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.attempts = attempts


class Engine:
    def __init__(
        self,
        config: GatewayConfig,
        providers: dict[str, Provider],
        *,
        cache: Cache,
        ledger: Ledger,
        breakers: BreakerStore | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        missing = set(config.providers) - set(providers)
        if missing:
            raise ValueError(f"no provider instance for {sorted(missing)}")
        self.config = config
        self.providers = providers
        self.cache = cache
        self.ledger = ledger
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()
        self.breaker_store = breakers or MemoryBreakerStore(clock)

    def breaker(self, target: Target) -> CircuitBreaker:
        # Per target, not per provider: through an aggregator like OpenRouter one model can be
        # down while the rest are fine.
        resilience = self.config.resilience
        return CircuitBreaker(
            self.breaker_store,
            target.key,
            failure_threshold=resilience.breaker_failure_threshold,
            reset_after_s=resilience.breaker_reset_s,
            probe_timeout_s=resilience.request_deadline_s,
        )

    async def complete(self, payload: dict[str, Any], ctx: RequestContext) -> Completion:
        with tracer.start_as_current_span("switchyard.chat_completion") as span:
            span.set_attribute("switchyard.request_id", request_id.get())
            span.set_attribute("switchyard.client", ctx.user)
            span.set_attribute("switchyard.feature", ctx.feature)
            try:
                if ctx.verify is VerifyMode.OFF:
                    completion = await self._complete(payload, ctx)
                else:
                    completion = await self._checked(payload, ctx)
            except GatewayError as exc:
                span.set_attribute("switchyard.error_code", exc.code)
                span.set_attribute("http.response.status_code", exc.status)
                span.set_attribute("switchyard.attempts", len(exc.attempts))
                raise
            span.set_attribute("switchyard.route", completion.decision.route)
            span.set_attribute("switchyard.route_reason", completion.decision.reason)
            span.set_attribute("switchyard.target", completion.target)
            span.set_attribute("switchyard.cache", completion.cache)
            span.set_attribute("switchyard.cost_usd", completion.cost_usd)
            span.set_attribute("switchyard.attempts", len(completion.attempts))
            if completion.claim is not None:
                span.set_attribute("switchyard.claim", completion.claim.claim)
                span.set_attribute("switchyard.claim_reason", completion.claim.reason)
            return completion

    async def _checked(self, payload: dict[str, Any], ctx: RequestContext) -> Completion:
        """Answer with the claim check. All model calls share one deadline, and the caller sees
        their total cost and every attempt."""
        deadline = self._clock() + self.config.resilience.request_deadline_s
        attempts: list[Attempt] = []
        answers: list[Completion] = []

        async def ask(
            request: dict[str, Any], *, extra: bool = False, fresh: bool = False
        ) -> Completion:
            call_ctx = replace(ctx, cache_mode=CacheMode.BYPASS) if fresh else ctx
            try:
                answer = await self._complete(request, call_ctx, deadline)
            except GatewayError as exc:
                attempts.extend(exc.attempts)
                if extra:
                    raise ExtraCallFailed from None
                raise
            attempts.extend(answer.attempts)
            answers.append(answer)
            return answer

        final, body, claim = await guarded(payload, ctx.verify, self.config.claim_check, ask)
        paid = {a.cost_source for a in answers if a.cache != "hit"} or {final.cost_source}
        return replace(
            final,
            body=body,
            attempts=tuple(attempts),
            cost_usd=sum(a.cost_usd for a in answers),
            cost_source=paid.pop() if len(paid) == 1 else "mixed",
            claim=claim,
        )

    async def _complete(
        self, payload: dict[str, Any], ctx: RequestContext, deadline: float | None = None
    ) -> Completion:
        try:
            decision = choose_route(self.config, payload)
        except UnknownModelError as exc:
            raise GatewayError(404, str(exc), code="model_not_found") from None
        route = self.config.routes[decision.route]

        key: str | None = None
        if self.config.cache.enabled and is_cacheable(payload, ctx.cache_mode):
            key = cache_key(decision.route, payload)
            cached = await self.cache.get(key)
            if cached is not None:
                return await self._cached(cached, decision, ctx)

        resilience = self.config.resilience
        if deadline is None:
            deadline = self._clock() + resilience.request_deadline_s
        attempts: list[Attempt] = []
        last_error: ProviderError | None = None
        rejections = 0

        for target in route.targets:
            breaker = self.breaker(target)
            provider = self.providers[target.provider]
            provider_timeout = self.config.providers[target.provider].timeout_s
            for attempt_no in range(resilience.attempts_per_target):
                remaining = deadline - self._clock()
                if remaining <= 0:
                    raise GatewayError(
                        504,
                        f"request deadline of {resilience.request_deadline_s:g}s exceeded",
                        code="deadline_exceeded",
                        attempts=tuple(attempts),
                    )
                if not await breaker.allow():
                    attempts.append(Attempt(target.key, "circuit_open"))
                    break
                started = self._clock()
                try:
                    result = await self._call(
                        provider,
                        payload,
                        target,
                        attempt_no=attempt_no,
                        timeout_s=min(provider_timeout, remaining),
                    )
                except ProviderError as exc:
                    attempts.append(
                        Attempt(target.key, "error", exc.status, str(exc), self._ms(started))
                    )
                    last_error = exc
                    if exc.disposition is Disposition.REJECTED:
                        await breaker.release_probe()
                        rejections += 1
                        break
                    await breaker.record_failure()
                    if exc.disposition is Disposition.FAILOVER:
                        break
                    if attempt_no + 1 < resilience.attempts_per_target:
                        delay = backoff_delay(
                            attempt_no,
                            base_s=resilience.backoff_base_s,
                            max_s=resilience.backoff_max_s,
                            rng=self._rng,
                        )
                        await self._sleep(min(delay, max(0.0, deadline - self._clock())))
                    continue

                await breaker.record_success()
                attempts.append(Attempt(target.key, "ok", 200, None, self._ms(started)))
                cost, source = request_cost_usd(target, result.usage, result.body)
                if key is not None:
                    await self.cache.set(
                        key, {"body": result.body, "target": target.key, "cost_usd": cost}
                    )
                await self._record(
                    UsageRecord(
                        user=ctx.user,
                        feature=ctx.feature,
                        route=decision.route,
                        target=target.key,
                        prompt_tokens=result.usage.prompt_tokens,
                        completion_tokens=result.usage.completion_tokens,
                        cost_usd=cost,
                        cache_hit=False,
                    ),
                    original_cost=cost,
                )
                return Completion(
                    body=result.body,
                    decision=decision,
                    target=target.key,
                    attempts=tuple(attempts),
                    cache="miss" if key else "skip",
                    cost_usd=cost,
                    cost_source=source,
                )

        tried = [a for a in attempts if a.outcome != "circuit_open"]
        if last_error is not None and rejections == len(tried):
            # Every target that was asked rejected the request itself: that's the caller's 4xx.
            raise GatewayError(
                last_error.status or 400,
                str(last_error),
                code="upstream_rejected_request",
                attempts=tuple(attempts),
            )
        if attempts and not tried:
            raise GatewayError(
                503,
                f"every target for {decision.route!r} is failing; circuits are open",
                code="all_circuits_open",
                attempts=tuple(attempts),
            )
        raise GatewayError(
            502,
            f"every target for {decision.route!r} failed; last error: {last_error}",
            code="all_targets_failed",
            attempts=tuple(attempts),
        )

    async def _cached(
        self, cached: dict[str, Any], decision: RouteDecision, ctx: RequestContext
    ) -> Completion:
        body = cached["body"]
        usage = body.get("usage") or {}
        await self._record(
            UsageRecord(
                user=ctx.user,
                feature=ctx.feature,
                route=decision.route,
                target=cached["target"],
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                cost_usd=0.0,
                cache_hit=True,
            ),
            original_cost=float(cached["cost_usd"]),
        )
        return Completion(
            body=body,
            decision=decision,
            target=cached["target"],
            attempts=(),
            cache="hit",
            cost_usd=0.0,
            cost_source="cache",
        )

    async def _call(
        self,
        provider: Provider,
        payload: dict[str, Any],
        target: Target,
        *,
        attempt_no: int,
        timeout_s: float,
    ) -> ChatResult:
        with tracer.start_as_current_span("switchyard.upstream_attempt") as span:
            span.set_attribute("switchyard.target", target.key)
            span.set_attribute("switchyard.attempt", attempt_no)
            try:
                # The provider's own timeout bounds network waits, but a response that keeps
                # trickling in, or a client that rounds timeouts up, could still run past it.
                # This hard cap is what keeps an attempt inside the request deadline.
                try:
                    async with asyncio.timeout(timeout_s):
                        result = await provider.chat(
                            payload, model=target.model, timeout_s=timeout_s
                        )
                except TimeoutError:
                    raise ProviderError(
                        f"{target.provider}: timed out after {timeout_s:.1f}s",
                        status=None,
                        disposition=Disposition.FAILOVER,
                    ) from None
            except ProviderError as exc:
                span.set_attribute("switchyard.outcome", "error")
                span.set_attribute("switchyard.disposition", exc.disposition.value)
                if exc.status is not None:
                    span.set_attribute("http.response.status_code", exc.status)
                raise
            span.set_attribute("switchyard.outcome", "ok")
            span.set_attribute("gen_ai.usage.input_tokens", result.usage.prompt_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", result.usage.completion_tokens)
            return result

    async def _record(self, record: UsageRecord, *, original_cost: float) -> None:
        # The model's work is done and paid for; a ledger outage must not turn it into an error.
        try:
            await self.ledger.record(record, original_cost=original_cost)
        except Exception:
            log.exception("ledger write failed for %s/%s", record.user, record.feature)

    def _ms(self, started: float) -> float:
        return round((self._clock() - started) * 1000, 1)

    async def aclose(self) -> None:
        await asyncio.gather(*(p.aclose() for p in self.providers.values()))
