"""OpenAI-compatible HTTP API. Any OpenAI SDK works by changing base_url to this gateway."""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from switchyard import __version__
from switchyard.auth import AuthError, KeyRing
from switchyard.cache import CacheMode
from switchyard.claims.guard import VerifyMode
from switchyard.config import GatewayConfig, load_config
from switchyard.engine import (
    Attempt,
    Completion,
    Engine,
    GatewayError,
    RequestContext,
    StreamedCompletion,
)
from switchyard.limits import ClientLimiter, Counters, MemoryCounters, RedisCounters
from switchyard.local import Local, LocalOnlyMiddleware
from switchyard.providers import build_providers
from switchyard.providers.base import Usage
from switchyard.router import available_models
from switchyard.state import State, build_state
from switchyard.telemetry import configure_tracing, log_access, request_id

Report = Callable[..., None]  # Takes the fields of one line of the access log.


class ChatRequest(BaseModel):
    """Validates only what the gateway reads; every other field (tools, tool_choice,
    response_format, ...) passes through to the provider untouched."""

    model_config = ConfigDict(extra="allow")

    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool | None = False


def create_app(
    config: GatewayConfig, engine: Engine | None = None, *, local: Local | None = None
) -> FastAPI:
    """With `local`, the server is for this computer only and has a status page (ADR 0010)."""
    keyring = KeyRing.from_config(config.auth)
    state: State | None = None
    if engine is None:
        state = build_state(config)
        engine = Engine(
            config,
            build_providers(config),
            cache=state.cache,
            ledger=state.ledger,
            breakers=state.breakers,
        )
    state_description = state.description if state else "injected"
    tracing = configure_tracing()
    redis_client = state.redis if state else None

    counters: Counters = (
        MemoryCounters()
        if redis_client is None
        else RedisCounters(redis_client, prefix=config.state.key_prefix, namespace="limits")
    )
    limiter = ClientLimiter(dict(config.auth.client_limits), counters)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.aclose()
        if state is not None:
            await state.aclose()

    # FastAPI's own pages load scripts from another server, which could then use the gateway.
    pages: dict[str, Any] = {} if local is None else {"openapi_url": None}
    app = FastAPI(title="Switchyard", version="0.1.0", lifespan=lifespan, **pages)
    app.add_middleware(RequestIdMiddleware)
    if local is not None:
        app.include_router(local.router(engine.ledger))
        app.add_middleware(LocalOnlyMiddleware, port=local.port)  # Added last, so it runs first.
    report: Report = log_access if local is None else local.report
    app.state.engine = engine

    def authenticate(authorization: str | None) -> str | None:
        try:
            return keyring.client_for(authorization)
        except AuthError as exc:
            raise GatewayError(401, str(exc), code="invalid_api_key") from None

    @app.exception_handler(GatewayError)
    async def _gateway_error(request: Request, exc: GatewayError) -> JSONResponse:
        headers = {}
        error: dict[str, Any] = {"message": exc.message, "type": "switchyard", "code": exc.code}
        if exc.attempts:
            headers["x-switchyard-attempts"] = _attempts_header(exc.attempts)
            error["attempts"] = [_attempt_json(a) for a in exc.attempts]
        return JSONResponse(status_code=exc.status, content={"error": error}, headers=headers)

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "state": state_description,
            "tracing": tracing,
        }

    @app.get("/v1/models")
    async def models(authorization: Annotated[str | None, Header()] = None) -> dict[str, Any]:
        authenticate(authorization)
        return {
            "object": "list",
            "data": [
                {"id": name, "object": "model", "owned_by": "switchyard"}
                for name in available_models(config)
            ],
        }

    @app.post("/v1/chat/completions")
    async def chat_completions(
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
        x_switchyard_user: Annotated[str | None, Header()] = None,
        x_switchyard_feature: Annotated[str | None, Header()] = None,
        x_switchyard_cache: Annotated[str | None, Header()] = None,
        x_switchyard_verify: Annotated[str | None, Header()] = None,
    ) -> Response:
        client = authenticate(authorization)
        try:
            raw = await request.json()
        except ValueError:
            raise GatewayError(400, "request body must be JSON", code="invalid_json") from None
        try:
            chat = ChatRequest.model_validate(raw)
        except ValidationError as exc:
            raise GatewayError(400, _first_error(exc), code="invalid_request") from None
        if chat.stream and not isinstance(raw.get("stream_options") or {}, dict):
            raise GatewayError(400, "stream_options: must be an object", code="invalid_request")
        try:
            cache_mode = CacheMode.parse(x_switchyard_cache)
        except ValueError as exc:
            raise GatewayError(400, str(exc), code="invalid_cache_mode") from None
        try:
            verify = VerifyMode.parse(x_switchyard_verify)
        except ValueError as exc:
            raise GatewayError(400, str(exc), code="invalid_verify_mode") from None

        # A key's name is the trusted identity; the header only refines it when auth is off.
        user = client or x_switchyard_user or raw.get("user") or "anonymous"
        ctx = RequestContext(
            user=str(user),
            feature=x_switchyard_feature or "default",
            cache_mode=cache_mode,
            verify=verify,
        )
        await limiter.admit(client)
        payload = chat.model_dump(exclude={"stream"})
        if chat.stream:
            opening = engine.stream(payload, ctx)
            if local is not None:
                opening = local.explained(opening)
            return await _streamed(request, opening, ctx, limiter, client, report)
        work = engine.complete(payload, ctx)
        if local is not None:
            work = local.explained(work)
        completion = await observed(work, ctx, report)
        await limiter.charge(client, completion.cost_usd)
        return JSONResponse(content=completion.body, headers=_completion_headers(completion))

    @app.get("/v1/usage")
    async def usage(
        authorization: Annotated[str | None, Header()] = None,
        group_by: Annotated[str, Query(pattern="^(user|feature|route|target)$")] = "feature",
    ) -> dict[str, Any]:
        client = authenticate(authorization)
        # Admins (and an open gateway with no key) see everyone; other clients see themselves.
        scope = None if client is None or client in config.auth.admin_clients else client
        try:
            totals = await engine.ledger.totals(group_by, user=scope)
        except Exception:
            raise GatewayError(
                503, "usage ledger is unavailable", code="ledger_unavailable"
            ) from None
        return {
            "group_by": group_by,
            "scope": "all" if scope is None else scope,
            "data": {name: asdict(t) for name, t in sorted(totals.items())},
        }

    return app


async def _streamed(
    request: Request,
    opening: Coroutine[Any, Any, StreamedCompletion],
    ctx: RequestContext,
    limiter: ClientLimiter,
    client: str | None,
    report: Report,
) -> Response:
    """Answer piece by piece. Until the first piece, a failure is an ordinary HTTP error."""
    started = time.perf_counter()
    try:
        stream = await _unless_gone(request, opening)
    except GatewayError as exc:
        _log_failure(exc, ctx, started, report, stream=True)
        raise
    if stream is None:
        report(
            kind="chat",
            status=CLIENT_LEFT,
            client=ctx.user,
            feature=ctx.feature,
            stream=True,
            ending="client_left",
            latency_ms=_since(started),
        )
        return Response(status_code=CLIENT_LEFT)
    first_piece_ms = _since(started)
    known, answer = stream.known, stream.answer

    async def finish() -> None:
        await answer.close()
        assert answer.bill is not None
        await limiter.charge(client, answer.bill.cost_usd)
        claim = answer.claim or known.claim
        report(
            kind="chat",
            status=200,
            client=ctx.user,
            feature=ctx.feature,
            route=known.decision.route,
            reason=known.decision.reason,
            target=known.target,
            cache=known.cache,
            attempts=_attempts_header(known.attempts),
            cost_usd=answer.bill.cost_usd,
            cost_source=answer.bill.cost_source,
            latency_ms=_since(started),
            stream=True,
            ending=answer.ending,
            first_piece_ms=first_piece_ms,
            **_tokens(None if known.cache == "hit" else answer.bill.usage, answer.cut_off),
            **({} if claim is None else {"claim": claim.claim, "claim_reason": claim.reason}),
        )

    headers = _completion_headers(known)
    if known.body == {}:  # Still being written, so its cost isn't known yet.
        del headers["x-switchyard-cost-usd"], headers["x-switchyard-cost-source"]
    return _EventStream(answer, finish, headers)


# No standard code exists. 499 is what nginx logs when a client hangs up; nobody receives it.
CLIENT_LEFT = 499


async def _unless_gone[T](request: Request, work: Coroutine[Any, Any, T]) -> T | None:
    """The result of `work`, or None if the client hangs up first. The work is then cancelled."""
    task = asyncio.ensure_future(work)
    gone = asyncio.ensure_future(_wait_until_gone(request))
    try:
        await asyncio.wait({task, gone}, return_when=asyncio.FIRST_COMPLETED)
        return await task if task.done() else None
    finally:
        gone.cancel()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, gone, return_exceptions=True)


async def _wait_until_gone(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


class _EventStream(StreamingResponse):
    """Always runs `finish`, also when the client hangs up in the middle."""

    def __init__(
        self,
        events: AsyncIterable[str],
        finish: Callable[[], Awaitable[None]],
        headers: dict[str, str],
    ) -> None:
        super().__init__(
            events,
            media_type="text/event-stream",
            # Without the second header, nginx collects the pieces and sends them together.
            headers={"cache-control": "no-cache", "x-accel-buffering": "no", **headers},
        )
        self._finish = finish

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        except ClientDisconnect:
            pass
        finally:
            await self._finish()


def _log_failure(
    exc: GatewayError, ctx: RequestContext, started: float, report: Report, **more: Any
) -> None:
    if exc.plain is not None:
        more["problem"] = exc.plain
    report(
        kind="chat",
        status=exc.status,
        code=exc.code,
        client=ctx.user,
        feature=ctx.feature,
        attempts=_attempts_header(exc.attempts),
        latency_ms=_since(started),
        **more,
    )


async def observed(
    work: Awaitable[Completion], ctx: RequestContext, report: Report = log_access
) -> Completion:
    """Run one completion and write its access-log line, success or failure."""
    started = time.perf_counter()
    try:
        completion = await work
    except GatewayError as exc:
        _log_failure(exc, ctx, started, report)
        raise
    claim = completion.claim
    report(
        kind="chat",
        status=200,
        client=ctx.user,
        feature=ctx.feature,
        route=completion.decision.route,
        reason=completion.decision.reason,
        target=completion.target,
        cache=completion.cache,
        attempts=_attempts_header(completion.attempts),
        cost_usd=completion.cost_usd,
        latency_ms=_since(started),
        **_tokens(completion.usage, completion.cut_off),
        **({} if claim is None else {"claim": claim.claim, "claim_reason": claim.reason}),
    )
    return completion


def _tokens(usage: Usage | None, cut_off: bool) -> dict[str, Any]:
    """For the access log. No `cached_tokens` means that the provider didn't report them."""
    found: dict[str, Any] = {"cut_off": True} if cut_off else {}
    if usage is not None and usage.cached_tokens is not None:
        found |= {"prompt_tokens": usage.prompt_tokens, "cached_tokens": usage.cached_tokens}
    return found


def _since(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


class RequestIdMiddleware:
    """Echo the caller's x-request-id or mint one. Plain ASGI: FastAPI's @app.middleware("http")
    wraps every request in extra tasks and streams, which measurably cut throughput."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = next(
            (v for k, v in scope["headers"] if k == b"x-request-id"), uuid.uuid4().hex.encode()
        )[:128]
        token = request_id.set(rid.decode("latin-1"))

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-request-id", rid)]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id.reset(token)


def _completion_headers(c: Completion) -> dict[str, str]:
    return {
        "x-switchyard-route": c.decision.route,
        "x-switchyard-route-reason": c.decision.reason,
        "x-switchyard-target": c.target,
        "x-switchyard-cache": c.cache,
        "x-switchyard-cost-usd": f"{c.cost_usd:.8f}",
        "x-switchyard-cost-source": c.cost_source,
        "x-switchyard-attempts": _attempts_header(c.attempts),
        **({} if c.claim is None else c.claim.headers()),
    }


def _attempt_json(a: Attempt) -> dict[str, Any]:
    return {
        "target": a.target,
        "outcome": a.outcome,
        "status": a.status,
        "latency_ms": a.latency_ms,
        "error": a.error,
    }


def _attempts_header(attempts: tuple[Any, ...]) -> str:
    return ", ".join(
        f"{a.target}={a.outcome}" + (f":{a.status}" if a.status and a.outcome != "ok" else "")
        for a in attempts
    )


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(part) for part in err["loc"])
    return f"{where}: {err['msg']}" if where else str(err["msg"])


def app_from_env() -> FastAPI:
    """ASGI entry point: `uvicorn switchyard.app:app_from_env --factory`."""
    logging.basicConfig(level=os.environ.get("SWITCHYARD_LOG_LEVEL", "INFO"), format="%(message)s")
    return create_app(load_config(os.environ.get("SWITCHYARD_CONFIG", "switchyard.yaml")))
