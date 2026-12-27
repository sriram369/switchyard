"""What `switchyard start` adds to the gateway: a guard against other websites, a status page, and
errors that say what to do (ADR 0010)."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Coroutine
from dataclasses import asdict
from importlib.resources import files
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from switchyard import __version__
from switchyard.accounting import Ledger, UsageTotals
from switchyard.engine import GatewayError
from switchyard.spending import SpendBook
from switchyard.telemetry import log_access

KEEP = 100  # Requests on the status page.

# Fields of the access log that the page shows. The log never has messages or answers in it.
SHOWN = (
    "status", "code", "feature", "route", "target", "cache", "attempts", "cost_usd", "cost_source",
    "latency_ms", "stream", "ending", "claim", "claim_reason", "problem", "prompt_tokens",
    "cached_tokens", "cut_off",
)  # fmt: skip

_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/status/page.css": ("page.css", "text/css; charset=utf-8"),
    "/status/page.js": ("page.js", "text/javascript; charset=utf-8"),
    "/status/icon.svg": ("icon.svg", "image/svg+xml"),
    "/status/geist.woff2": ("geist.woff2", "font/woff2"),
    "/status/geist-mono.woff2": ("geist-mono.woff2", "font/woff2"),
}
_PAGE_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self';"
    " connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class Local:
    """One running `switchyard start`."""

    def __init__(
        self, *, port: int, book: SpendBook, simulated: bool, provider: str, models: list[str]
    ) -> None:
        self.port = port
        self.book = book
        self.simulated = simulated
        self._provider = provider
        self._models = models
        self._recent: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._failed = 0
        self._last_reason: str | None = None

    def report(self, **fields: Any) -> None:
        log_access(**fields)
        shown = {k: fields[k] for k in SHOWN if fields.get(k) is not None}
        self._recent.appendleft({"at": time.time(), **shown})
        self._failed += fields["status"] >= 400 and fields["status"] != 499  # 499: the client left

    async def explained[T](self, work: Coroutine[Any, Any, T]) -> T:
        try:
            done = await work
        except GatewayError as exc:
            plain = self._explain(exc)
            message = exc.message
            if plain and not exc.code.startswith("spending_"):
                message = f"{plain} Details: {exc.message}"
            raise GatewayError(
                exc.status, message, code=exc.code, attempts=exc.attempts, plain=plain
            ) from None
        self._last_reason = None
        return done

    def _see(self, words: str, page: str) -> str:
        known = self._provider == "OpenRouter"
        return f"{words} https://openrouter.ai/{page}." if known else ""

    def _explain(self, exc: GatewayError) -> str:
        tried = [a for a in exc.attempts if a.outcome == "error"]
        statuses = {a.status for a in tried}
        reason: str | None = None
        if exc.code.startswith("spending_"):
            return exc.message
        if tried and statuses == {401}:
            reason = (
                f"{self._provider} refused the key. Stop Switchyard, run `switchyard key remove`"
                " and start it again with a new key."
            )
        elif tried and statuses == {402}:
            reason = (
                f"{self._provider} says that there is no credit left for this key."
                f"{self._see(' Add credit at', 'settings/credits')}"
            )
        elif tried and statuses == {403}:
            reason = (
                f"{self._provider} does not allow this key to do that. The key may have reached its"
                f" own spending limit.{self._see(' See', 'keys')}"
            )
        elif tried and all("ClientConnector" in (a.error or "") for a in tried):
            reason = f"{self._provider} could not be reached. Is this computer online?"
        elif tried and all("timed out" in (a.error or "") for a in tried):
            reason = (
                "No model answered within its time limit. To allow more time, raise timeout_s in"
                " the config file."
            )
        if reason is not None:
            self._last_reason = reason
            return reason
        if exc.code == "all_circuits_open":
            wait = "The last calls failed, so Switchyard waits a moment before it asks again."
            return f"{wait} {self._last_reason or ''}".strip()
        return {
            "all_targets_failed": "Every model for this request failed.",
            "deadline_exceeded": "No model answered in time.",
            "upstream_rejected_request": "The models refused this request.",
            "model_not_found": "The app asked for a model name that is not in the config."
            f" It has: {', '.join(self._models)}.",
        }.get(exc.code, "The request failed.")

    async def status(self, ledger: Ledger) -> dict[str, Any]:
        total = UsageTotals()
        for part in (await ledger.totals("feature")).values():
            total.merge(part)
        today = self.book.today()
        return {
            "version": __version__,
            "url": f"http://127.0.0.1:{self.port}/v1",
            "simulated": self.simulated,
            "models": self._models,
            "today": {**asdict(today), "counted_usd": today.counted_usd},
            "since_start": {
                "answers": total.requests,
                "saved_answers": total.cache_hits,
                "saved_usd": total.saved_usd,
                "cost_usd": total.cost_usd,
                "failed": self._failed,
                "prompt_cache": {
                    "read_tokens": total.cached_tokens,
                    "of_tokens": total.prompt_tokens_with_cache_report,
                    "saved_usd": total.prompt_cache_saved_usd,
                },
            },
            "recent": list(self._recent),
        }

    def router(self, ledger: Ledger) -> APIRouter:
        router = APIRouter(include_in_schema=False)
        folder = files("switchyard.page")

        def serve(path: str, name: str, media_type: str) -> None:
            body = folder.joinpath(name).read_bytes()

            @router.get(path)
            async def asset() -> Response:
                return Response(
                    body,
                    media_type=media_type,
                    headers={
                        "content-security-policy": _PAGE_POLICY,
                        "referrer-policy": "no-referrer",
                        "cache-control": "no-cache",
                    },
                )

        for path, (name, media_type) in _ASSETS.items():
            serve(path, name, media_type)

        @router.get("/status/data.json")
        async def data() -> Response:
            return JSONResponse(await self.status(ledger), headers={"cache-control": "no-store"})

        return router


class LocalOnlyMiddleware:
    """Refuses requests that a website sent, or that came in under another name than our own.

    Listening on 127.0.0.1 keeps other computers out, but not the websites that are open in this
    computer's browser."""

    def __init__(self, app: ASGIApp, *, port: int) -> None:
        self.app = app
        names = ("127.0.0.1", "localhost", "[::1]")
        self._hosts = {f"{name}:{port}".encode() for name in names}
        if port == 80:
            self._hosts |= {name.encode() for name in names}
        self._origins = {b"http://" + host for host in self._hosts}

    def _allowed(self, scope: Scope) -> bool:
        sent: dict[bytes, list[bytes]] = {}
        for name, value in scope["headers"]:
            sent.setdefault(name.lower(), []).append(value.strip().lower())
        hosts = sent.get(b"host", [])
        return (
            len(hosts) == 1
            and hosts[0] in self._hosts
            and all(origin in self._origins for origin in sent.get(b"origin", []))
            and all(site in (b"same-origin", b"none") for site in sent.get(b"sec-fetch-site", []))
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http" or not self._allowed(scope):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            refusal = JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "message": "Only programs on this computer can use this Switchyard, at"
                        " http://127.0.0.1. Requests from websites are refused.",
                        "type": "switchyard",
                        "code": "not_local",
                    }
                },
            )
            await refusal(scope, receive, send)
            return

        async def send_guarded(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                ]
            await send(message)

        await self.app(scope, receive, send_guarded)
