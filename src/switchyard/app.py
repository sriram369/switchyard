"""OpenAI-compatible HTTP API. Any OpenAI SDK works by changing base_url to this gateway."""

from __future__ import annotations

import logging
import os
import time
import uuid
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import FastAPI, Header, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from switchyard import __version__
from switchyard.auth import AuthError, KeyRing
from switchyard.cache import CacheMode
from switchyard.config import GatewayConfig, load_config
from switchyard.demo import Demo, DemoRequest, attempts_json, client_ip
from switchyard.engine import Completion, Engine, GatewayError, RequestContext
from switchyard.limits import ClientLimiter, Counters, MemoryCounters, RedisCounters
from switchyard.providers import build_providers
from switchyard.router import available_models
from switchyard.state import State, build_state
from switchyard.telemetry import configure_tracing, log_access, request_id


class ChatRequest(BaseModel):
    """Validates only what the gateway reads; every other field (tools, tool_choice,
    response_format, ...) passes through to the provider untouched."""

    model_config = ConfigDict(extra="allow")

    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False


def create_app(config: GatewayConfig, engine: Engine | None = None) -> FastAPI:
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

    def counters(namespace: str) -> Counters:
        if redis_client is None:
            return MemoryCounters()
        return RedisCounters(redis_client, prefix=config.state.key_prefix, namespace=namespace)

    limiter = ClientLimiter(dict(config.auth.client_limits), counters("limits"))
    shared = redis_client is not None
    demo = (
        Demo(config.demo, engine, counters("demo"), state="shared" if shared else "memory")
        if config.demo.enabled
        else None
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.aclose()
        if state is not None:
            await state.aclose()

    app = FastAPI(title="Switchyard", version="0.1.0", lifespan=lifespan)
    app.add_middleware(RequestIdMiddleware)
    if config.demo.enabled and config.demo.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.demo.allowed_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["content-type"],
            expose_headers=["x-request-id", "x-switchyard-attempts"],
            max_age=600,
        )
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
            error["attempts"] = attempts_json(exc.attempts)
        return JSONResponse(status_code=exc.status, content={"error": error}, headers=headers)

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "state": state_description,
            "tracing": tracing,
            "demo": config.demo.enabled,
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
    ) -> JSONResponse:
        client = authenticate(authorization)
        try:
            raw = await request.json()
        except ValueError:
            raise GatewayError(400, "request body must be JSON", code="invalid_json") from None
        try:
            chat = ChatRequest.model_validate(raw)
        except ValidationError as exc:
            raise GatewayError(400, _first_error(exc), code="invalid_request") from None
        if chat.stream:
            raise GatewayError(400, "streaming is not supported yet", code="stream_unsupported")
        try:
            cache_mode = CacheMode.parse(x_switchyard_cache)
        except ValueError as exc:
            raise GatewayError(400, str(exc), code="invalid_cache_mode") from None

        # A key's name is the trusted identity; the header only refines it when auth is off.
        user = client or x_switchyard_user or raw.get("user") or "anonymous"
        ctx = RequestContext(
            user=str(user), feature=x_switchyard_feature or "default", cache_mode=cache_mode
        )
        await limiter.admit(client)
        completion = await observed(engine.complete(chat.model_dump(exclude={"stream"}), ctx), ctx)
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

    @app.post("/demo/chat")
    async def demo_chat(
        request: Request,
        x_forwarded_for: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        if demo is None:
            raise GatewayError(404, "the demo is not enabled here", code="demo_disabled")
        try:
            body = DemoRequest.model_validate(await request.json())
        except (ValueError, ValidationError) as exc:
            message = _first_error(exc) if isinstance(exc, ValidationError) else "body must be JSON"
            raise GatewayError(400, message, code="invalid_request") from None
        peer = request.client.host if request.client else None
        ip = client_ip(x_forwarded_for, peer, trust_forwarded=config.demo.trust_forwarded_for)
        started = time.perf_counter()
        try:
            result = await demo.chat(body, ip)
        except GatewayError as exc:
            log_access(
                kind="demo",
                status=exc.status,
                code=exc.code,
                attempts=len(exc.attempts),
                latency_ms=_since(started),
            )
            raise
        log_access(
            kind="demo",
            status=200,
            route=result["route"],
            target=result["target"],
            cache=result["cache"],
            attempts=len(result["attempts"]),
            cost_usd=result["cost_usd"],
            latency_ms=result["latency_ms"],
            simulated_outage=body.simulate_outage,
        )
        return result

    @app.get("/demo/stats")
    async def demo_stats() -> dict[str, Any]:
        if demo is None:
            raise GatewayError(404, "the demo is not enabled here", code="demo_disabled")
        return await demo.stats()

    return app


async def observed(work: Awaitable[Completion], ctx: RequestContext) -> Completion:
    """Run one completion and write its access-log line, success or failure."""
    started = time.perf_counter()
    try:
        completion = await work
    except GatewayError as exc:
        log_access(
            kind="chat",
            status=exc.status,
            code=exc.code,
            client=ctx.user,
            feature=ctx.feature,
            attempts=_attempts_header(exc.attempts),
            latency_ms=_since(started),
        )
        raise
    log_access(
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
    )
    return completion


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
