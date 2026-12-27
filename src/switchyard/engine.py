"""The request path: route, cache, try targets with retry and failover, account, cache again."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any, Literal

from opentelemetry import trace

from switchyard.accounting import (
    Ledger,
    UsageRecord,
    estimated_usage,
    prompt_cache_saving_usd,
    request_cost_usd,
)
from switchyard.answer_stream import AnswerStream, Bill, Ending, OpenStream, read_first_piece
from switchyard.cache import Cache, CacheMode, cache_key, is_cacheable
from switchyard.chunks import as_chunks, is_cut_off
from switchyard.claims.guard import (
    ClaimReport,
    ExtraCallFailed,
    RequestRefused,
    VerifyMode,
    guarded,
)
from switchyard.config import GatewayConfig, Target
from switchyard.prompt_cache import asks_for_long_cache, marked
from switchyard.providers.base import (
    ChatResult,
    Disposition,
    Provider,
    ProviderError,
    Usage,
    usage_from_body,
)
from switchyard.resilience import BreakerStore, CircuitBreaker, MemoryBreakerStore, backoff_delay
from switchyard.router import RouteDecision, UnknownModelError, choose_route
from switchyard.spending import Hold, NoCap, Purse, SpendingRefused, settle_failure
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
    usage: Usage | None = None  # Of all model calls. None for a saved answer.
    cut_off: bool = False  # The answer reached `max_tokens`, so its end is missing.


@dataclass(frozen=True)
class StreamedCompletion:
    """A stream that has started, and what is known about it so far. For an answer that was complete
    before it was sent, that is everything, including `cost_usd` and `claim`."""

    known: Completion
    answer: AnswerStream


class GatewayError(Exception):
    def __init__(
        self,
        status: int,
        message: str,
        *,
        code: str,
        attempts: tuple[Attempt, ...] = (),
        plain: str | None = None,
        refused: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.attempts = attempts
        self.plain = plain  # For the status page: never contains words from the provider.
        # At least one model refused the request itself, so another request might have worked.
        self.refused = refused


def _describe(span: trace.Span, completion: Completion) -> None:
    span.set_attribute("switchyard.route", completion.decision.route)
    span.set_attribute("switchyard.route_reason", completion.decision.reason)
    span.set_attribute("switchyard.target", completion.target)
    span.set_attribute("switchyard.cache", completion.cache)
    span.set_attribute("switchyard.cost_usd", completion.cost_usd)
    span.set_attribute("switchyard.attempts", len(completion.attempts))
    if completion.claim is not None:
        span.set_attribute("switchyard.claim", completion.claim.claim)
        span.set_attribute("switchyard.claim_reason", completion.claim.reason)


def _saved(
    body: dict[str, Any], target: Target, cost_usd: float, *, cut_off: bool
) -> dict[str, Any]:
    """An entry in the cache of whole answers."""
    entry = {"body": body, "target": target.key, "cost_usd": cost_usd}
    return {**entry, "cut_off": True} if cut_off else entry


def _describe_usage(span: trace.Span, usage: Usage) -> None:
    span.set_attribute("gen_ai.usage.input_tokens", usage.prompt_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", usage.completion_tokens)
    if usage.cached_tokens is not None:
        span.set_attribute("gen_ai.usage.cache_read.input_tokens", usage.cached_tokens)
    if usage.cache_write_tokens is not None:
        span.set_attribute("gen_ai.usage.cache_creation.input_tokens", usage.cache_write_tokens)


def _describe_error(span: trace.Span, exc: GatewayError) -> None:
    span.set_attribute("switchyard.error_code", exc.code)
    span.set_attribute("http.response.status_code", exc.status)
    span.set_attribute("switchyard.attempts", len(exc.attempts))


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
        purse: Purse | None = None,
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
        self._purse = purse or NoCap()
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
                _describe_error(span, exc)
                raise
            _describe(span, completion)
            return completion

    async def stream(self, payload: dict[str, Any], ctx: RequestContext) -> StreamedCompletion:
        """Wait for the first piece of the answer, with retry and failover as usual. The caller
        must read `events` and then always call `close`."""
        options = payload.get("stream_options") or {}
        wants_usage = options.get("include_usage") is True
        request = {k: v for k, v in payload.items() if k != "stream_options"}
        if ctx.verify is VerifyMode.ENFORCE:
            # The whole answer has to be checked before anyone sees a word of it.
            return self._replay(await self.complete(request, ctx), wants_usage)

        span = tracer.start_span("switchyard.chat_completion")
        span.set_attribute("switchyard.request_id", request_id.get())
        span.set_attribute("switchyard.client", ctx.user)
        span.set_attribute("switchyard.feature", ctx.feature)
        span.set_attribute("switchyard.stream", True)
        try:
            with trace.use_span(span):
                return await self._stream(request, options, wants_usage, ctx, span)
        except BaseException as exc:
            if isinstance(exc, GatewayError):
                _describe_error(span, exc)
            span.end()
            raise

    async def _stream(
        self,
        request: dict[str, Any],
        options: dict[str, Any],
        wants_usage: bool,
        ctx: RequestContext,
        span: trace.Span,
    ) -> StreamedCompletion:
        deadline = self._clock() + self.config.resilience.request_deadline_s
        decision, key, cached = await self._look_up(request, ctx)
        if cached is not None:
            if ctx.verify is not VerifyMode.OFF:
                cached = await self._checked(request, ctx, cached)
            _describe(span, cached)
            span.end()
            return self._replay(cached, wants_usage)

        upstream = {**request, "stream_options": {**options, "include_usage": True}}

        async def start(
            target: Target, attempt_no: int, timeout_s: float
        ) -> tuple[OpenStream, Hold]:
            return await self._start(upstream, target, attempt_no=attempt_no, timeout_s=timeout_s)

        target, (opened, hold), attempts = await self._first_working(decision, deadline, start)
        known = Completion(
            body={},
            decision=decision,
            target=target.key,
            attempts=attempts,
            cache="miss" if key else "skip",
            cost_usd=0.0,
            cost_source="estimate",
        )

        long_cache = asks_for_long_cache(request)

        def price(body: dict[str, Any]) -> Bill:
            if body.get("usage"):
                usage = usage_from_body(body)
                cost = request_cost_usd(target, usage, body, long_cache=long_cache)
                return Bill(*cost, usage)
            # Cut off. Providers count what came from their cache only at the end, so OpenRouter
            # bills the input at its full price then, and so do we.
            usage = estimated_usage(request, body)
            return Bill(request_cost_usd(target, usage, {})[0], "estimate", usage)

        async def judge(body: dict[str, Any], bill: Bill) -> tuple[ClaimReport, Bill]:
            first = replace(
                known,
                body=body,
                cost_usd=bill.cost_usd,
                cost_source=bill.cost_source,
                usage=bill.usage,
                cut_off=is_cut_off(body, hold.payload),
            )
            with trace.use_span(span):
                done = await self._checked(request, ctx, first=first)
            assert done.claim is not None
            return done.claim, Bill(done.cost_usd, done.cost_source, done.usage or bill.usage)

        async def settle(ending: Ending, body: dict[str, Any], bill: Bill) -> None:
            if bill.cost_source == "estimate":
                hold.unknown()
            else:
                hold.settle(bill.cost_usd)
            breaker = self.breaker(target)
            if ending == "complete":
                await breaker.record_stream_success()
            elif ending == "interrupted":
                await breaker.record_failure()
            else:
                await breaker.release_probe()
            if ending == "complete" and key is not None:
                await self.cache.set(
                    key,
                    _saved(body, target, bill.cost_usd, cut_off=is_cut_off(body, hold.payload)),
                )
            await self._record_call(ctx, decision, target, bill.usage, bill.cost_usd, long_cache)
            _describe_usage(span, bill.usage)
            span.set_attribute("switchyard.ending", ending)
            assert answer.bill is not None
            _describe(span, replace(known, cost_usd=answer.bill.cost_usd, claim=answer.claim))
            span.end()

        answer = AnswerStream(
            opened,
            wants_usage=wants_usage,
            pause_s=self.config.timeout_for(decision.route, target),
            max_s=self.config.resilience.stream_max_s,
            clock=self._clock,
            price=price,
            settle=settle,
            is_cut_off=lambda body: is_cut_off(body, hold.payload),
            judge=None if ctx.verify is VerifyMode.OFF else judge,
        )
        return StreamedCompletion(known, answer)

    async def _checked(
        self, payload: dict[str, Any], ctx: RequestContext, first: Completion | None = None
    ) -> Completion:
        """Answer with the claim check. All model calls share one deadline, and the caller sees
        their total cost and every attempt. With `first`, that answer is checked."""
        deadline = self._clock() + self.config.resilience.request_deadline_s
        attempts: list[Attempt] = []
        answers: list[Completion] = [] if first is None else [first]

        async def ask(
            request: dict[str, Any],
            *,
            extra: bool = False,
            fresh: bool = False,
            changed: bool = False,
        ) -> Completion:
            if first is not None and not extra:
                return first
            call_ctx = replace(ctx, cache_mode=CacheMode.BYPASS) if fresh else ctx
            try:
                answer = await self._complete(request, call_ctx, deadline)
            except GatewayError as exc:
                attempts.extend(exc.attempts)
                if extra:
                    raise ExtraCallFailed from None
                if changed and exc.refused:
                    raise RequestRefused from None
                exc.attempts = tuple(attempts)
                raise
            attempts.extend(answer.attempts)
            answers.append(answer)
            return answer

        final, body, claim = await guarded(payload, ctx.verify, self.config.claim_check, ask)
        paid = {a.cost_source for a in answers if a.cache != "hit"} or {final.cost_source}
        usages = [a.usage for a in answers if a.usage is not None]
        return replace(
            final,
            body=body,
            attempts=tuple(attempts),
            cost_usd=sum(a.cost_usd for a in answers),
            cost_source=paid.pop() if len(paid) == 1 else "mixed",
            claim=claim,
            usage=sum(usages[1:], usages[0]) if usages else None,
        )

    async def _complete(
        self, payload: dict[str, Any], ctx: RequestContext, deadline: float | None = None
    ) -> Completion:
        decision, key, cached = await self._look_up(payload, ctx)
        if cached is not None:
            return cached
        if deadline is None:
            deadline = self._clock() + self.config.resilience.request_deadline_s

        async def call(target: Target, attempt_no: int, timeout_s: float) -> ChatResult:
            return await self._call(payload, target, attempt_no=attempt_no, timeout_s=timeout_s)

        target, result, attempts = await self._first_working(decision, deadline, call)
        await self.breaker(target).record_success()
        long_cache = asks_for_long_cache(payload)
        cost, source = request_cost_usd(target, result.usage, result.body, long_cache=long_cache)
        if key is not None:
            await self.cache.set(key, _saved(result.body, target, cost, cut_off=result.cut_off))
        await self._record_call(ctx, decision, target, result.usage, cost, long_cache)
        return Completion(
            body=result.body,
            decision=decision,
            target=target.key,
            attempts=attempts,
            cache="miss" if key else "skip",
            cost_usd=cost,
            cost_source=source,
            usage=result.usage,
            cut_off=result.cut_off,
        )

    async def _look_up(
        self, payload: dict[str, Any], ctx: RequestContext
    ) -> tuple[RouteDecision, str | None, Completion | None]:
        """The route, the cache key if this request may be cached, and the saved answer."""
        try:
            decision = choose_route(self.config, payload)
        except UnknownModelError as exc:
            raise GatewayError(404, str(exc), code="model_not_found") from None
        if not (self.config.cache.enabled and is_cacheable(payload, ctx.cache_mode)):
            return decision, None, None
        key = cache_key(decision.route, payload)
        saved = await self.cache.get(key)
        if saved is None:
            return decision, key, None
        return decision, key, await self._cached(saved, decision, ctx)

    async def _first_working[T](
        self,
        decision: RouteDecision,
        deadline: float,
        call: Callable[[Target, int, float], Awaitable[T]],
    ) -> tuple[Target, T, tuple[Attempt, ...]]:
        """Try the route's targets in order, with retry and failover. The caller tells the breaker
        about the success, because a stream that started may still fail."""
        resilience = self.config.resilience
        attempts: list[Attempt] = []
        last_error: ProviderError | None = None
        rejections = 0

        for target in self.config.routes[decision.route].targets:
            breaker = self.breaker(target)
            timeout = self.config.timeout_for(decision.route, target)
            for attempt_no in range(resilience.attempts_per_target):
                remaining = deadline - self._clock()
                if remaining <= 0:
                    raise GatewayError(
                        504,
                        f"request deadline of {resilience.request_deadline_s:g}s exceeded",
                        code="deadline_exceeded",
                        attempts=tuple(attempts),
                        refused=rejections > 0,
                    )
                if not await breaker.allow():
                    attempts.append(Attempt(target.key, "circuit_open"))
                    break
                started = self._clock()
                try:
                    result = await call(target, attempt_no, min(timeout, remaining))
                except asyncio.CancelledError:
                    # The client left. That says nothing about the target.
                    await breaker.release_probe()
                    raise
                except SpendingRefused as exc:
                    await breaker.release_probe()
                    raise GatewayError(
                        exc.status,
                        str(exc),
                        code=exc.code,
                        attempts=tuple(attempts),
                        # A shorter request may still fit under the cap.
                        refused=rejections > 0 or not attempts,
                    ) from None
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

                attempts.append(Attempt(target.key, "ok", 200, None, self._ms(started)))
                return target, result, tuple(attempts)

        tried = [a for a in attempts if a.outcome != "circuit_open"]
        if last_error is not None and rejections == len(tried):
            # Every target that was asked rejected the request itself: that's the caller's 4xx.
            raise GatewayError(
                last_error.status or 400,
                str(last_error),
                code="upstream_rejected_request",
                attempts=tuple(attempts),
                refused=True,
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
            refused=rejections > 0,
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
            cut_off=cached.get("cut_off", False),
        )

    async def _call(
        self, payload: dict[str, Any], target: Target, *, attempt_no: int, timeout_s: float
    ) -> ChatResult:
        # The provider's own timeout bounds network waits, but a response that keeps trickling in,
        # or a client that rounds timeouts up, could still run past it. The hard cap in `_within`
        # is what keeps an attempt inside the request deadline.
        with self._attempt(target, attempt_no) as span, self._held(target, payload) as hold:
            result = await self._within(
                timeout_s,
                target,
                self.providers[target.provider].chat(
                    hold.payload, model=target.model, timeout_s=timeout_s
                ),
            )
            if result.body.get("usage"):
                long_cache = asks_for_long_cache(payload)
                hold.settle(
                    request_cost_usd(target, result.usage, result.body, long_cache=long_cache)[0]
                )
            else:
                hold.unknown()
            _describe_usage(span, result.usage)
            return replace(result, cut_off=is_cut_off(result.body, hold.payload))

    async def _start(
        self, payload: dict[str, Any], target: Target, *, attempt_no: int, timeout_s: float
    ) -> tuple[OpenStream, Hold]:
        """Open a stream and read up to its first piece."""
        with self._attempt(target, attempt_no), self._held(target, payload) as hold:
            source = self.providers[target.provider].stream(hold.payload, model=target.model)
            try:
                return await self._within(timeout_s, target, read_first_piece(source)), hold
            except BaseException:
                await source.aclose()
                raise

    @contextmanager
    def _held(self, target: Target, payload: dict[str, Any]) -> Iterator[Hold]:
        """Set the highest cost of one call aside, and settle it if the call fails."""
        provider = self.config.providers[target.provider]
        hold = self._purse.hold(target, marked(payload, provider, target))
        try:
            yield hold
        except ProviderError as exc:
            settle_failure(hold, exc)
            raise
        except BaseException:
            hold.unknown()
            raise

    @contextmanager
    def _attempt(self, target: Target, attempt_no: int) -> Iterator[trace.Span]:
        with tracer.start_as_current_span("switchyard.upstream_attempt") as span:
            span.set_attribute("switchyard.target", target.key)
            span.set_attribute("switchyard.attempt", attempt_no)
            try:
                yield span
            except ProviderError as exc:
                span.set_attribute("switchyard.outcome", "error")
                span.set_attribute("switchyard.disposition", exc.disposition.value)
                if exc.status is not None:
                    span.set_attribute("http.response.status_code", exc.status)
                raise
            span.set_attribute("switchyard.outcome", "ok")

    @staticmethod
    async def _within[T](timeout_s: float, target: Target, work: Awaitable[T]) -> T:
        try:
            async with asyncio.timeout(timeout_s):
                return await work
        except TimeoutError:
            raise ProviderError(
                f"{target.provider}: timed out after {timeout_s:.1f}s",
                status=None,
                disposition=Disposition.FAILOVER,
            ) from None

    async def _record_call(
        self,
        ctx: RequestContext,
        decision: RouteDecision,
        target: Target,
        usage: Usage,
        cost: float,
        long_cache: bool,
    ) -> None:
        saved = None
        if usage.cached_tokens is not None:
            saved = prompt_cache_saving_usd(target, usage, long_cache=long_cache)
        await self._record(
            UsageRecord(
                user=ctx.user,
                feature=ctx.feature,
                route=decision.route,
                target=target.key,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                cost_usd=cost,
                cache_hit=False,
                cached_tokens=usage.cached_tokens,
                cache_write_tokens=usage.cache_write_tokens,
                prompt_cache_saved_usd=saved,
            ),
            original_cost=cost,
        )

    def _replay(self, done: Completion, wants_usage: bool) -> StreamedCompletion:
        """Send an answer that is already complete as a stream."""

        async def chunks() -> AsyncGenerator[dict[str, Any]]:
            for chunk in as_chunks(done.body):
                yield chunk

        bill = Bill(done.cost_usd, done.cost_source, usage_from_body(done.body))

        async def settle(ending: Ending, body: dict[str, Any], bill: Bill) -> None:
            return None  # Already charged and saved.

        async def judge(body: dict[str, Any], bill: Bill) -> tuple[ClaimReport, Bill]:
            assert done.claim is not None
            return done.claim, bill  # Already checked.

        answer = AnswerStream(
            OpenStream([], chunks()),
            wants_usage=wants_usage,
            pause_s=self.config.resilience.stream_max_s,
            max_s=self.config.resilience.stream_max_s,
            clock=self._clock,
            price=lambda _: bill,
            settle=settle,
            is_cut_off=lambda _: done.cut_off,
            judge=None if done.claim is None else judge,
        )
        return StreamedCompletion(done, answer)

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
