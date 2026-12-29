"""Any upstream that speaks the OpenAI chat completions API: OpenRouter, OpenAI, vLLM, etc.

Uses aiohttp rather than httpx: under 128 concurrent requests httpx's connection pool cut the
gateway to under 300 req/s while the same upstream served 2,400 req/s directly. See
docs/adr/0003-aiohttp-for-upstream-calls.md.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import AsyncGenerator, Callable
from typing import Any
from urllib.parse import urlparse
from urllib.request import getproxies_environment

import aiohttp

from switchyard.chunks import as_chunks
from switchyard.providers import sse
from switchyard.providers.base import (
    ChatResult,
    Disposition,
    ProviderError,
    classify_status,
    usage_from_body,
)


class OpenAICompatProvider:
    def __init__(self, name: str, *, base_url: str, api_key: str | None) -> None:
        self.name = name
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._session: aiohttp.ClientSession | None = None

    @classmethod
    def from_env(cls, name: str, *, base_url: str, api_key_env: str | None) -> OpenAICompatProvider:
        key = os.environ.get(api_key_env) if api_key_env else None
        return cls(name, base_url=base_url, api_key=key)

    def _client(self) -> aiohttp.ClientSession:
        # Created lazily: a session must be made inside the running event loop.
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(limit=0, ttl_dns_cache=300),
                headers=self._headers,
                # Resolved once here, not with trust_env=True, which re-reads proxy settings on
                # every request: on macOS that cut throughput by 22% at 128 concurrent requests.
                proxy=env_proxy(self._url),
            )
        return self._session

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        body = {**payload, "model": model}
        try:
            async with self._client().post(
                self._url,
                json=body,
                # aiohttp rounds timeouts of 5 s or more up to the next second by default.
                timeout=aiohttp.ClientTimeout(total=timeout_s, ceil_threshold=float("inf")),
            ) as response:
                status = response.status
                raw = await response.read()
        except TimeoutError as exc:
            raise ProviderError(
                f"{self.name}: timed out after {timeout_s:.1f}s",
                status=None,
                # A hung upstream will likely hang again; retrying it would spend the request's
                # deadline before any fallback is tried. Move on (ADR 0001).
                disposition=Disposition.FAILOVER,
            ) from exc
        except aiohttp.ClientError as exc:
            raise self._broken(exc) from exc

        data = self._answer(status, raw)
        return ChatResult(body=data, usage=usage_from_body(data))

    async def stream(
        self, payload: dict[str, Any], *, model: str
    ) -> AsyncGenerator[dict[str, Any]]:
        try:
            async with self._client().post(
                self._url,
                json={**payload, "model": model, "stream": True},
                timeout=aiohttp.ClientTimeout(total=None),
            ) as response:
                try:
                    if response.status == 200 and response.content_type == "text/event-stream":
                        async for chunk in sse.chunks(self.name, response.content.iter_any()):
                            yield chunk
                        return
                    # An error, or an upstream that doesn't stream and sent the whole answer.
                    body = self._answer(response.status, await response.read())
                finally:
                    # Not `release`: if the client left, the provider has to notice at once.
                    response.close()
        except aiohttp.ClientError as exc:
            raise self._broken(exc) from exc
        for chunk in as_chunks(body):
            yield chunk

    def _broken(self, exc: aiohttp.ClientError) -> ProviderError:
        return ProviderError(
            f"{self.name}: {type(exc).__name__}",
            status=None,
            disposition=Disposition.RETRY,
            sent=not isinstance(exc, aiohttp.ClientConnectorError),
        )

    def _answer(self, status: int, raw: bytes) -> dict[str, Any]:
        data = _json(raw)
        if status != 200:
            raise ProviderError(
                f"{self.name}: HTTP {status}: {self._without_key(_error_message(data, raw))}",
                status=status,
                disposition=classify_status(status),
            )
        if not isinstance(data, dict) or not data.get("choices"):
            # OpenRouter can return 200 with an error object when the upstream model fails.
            raise ProviderError(
                f"{self.name}: response had no choices: {self._without_key(repr(raw[:200]))}",
                status=200,
                disposition=Disposition.RETRY,
            )
        return data

    def _without_key(self, text: str) -> str:
        """Some providers repeat the key in "wrong key" errors, which clients and logs see."""
        return text.replace(self._key, "[key]") if self._key else text

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()


# Public at runtime (requests relies on it) but missing from typeshed's stubs.
_proxy_bypass: Callable[[str, dict[str, str]], bool] = urllib.request.__dict__[
    "proxy_bypass_environment"
]


def env_proxy(url: str) -> str | None:
    """The proxy for `url` from HTTP(S)_PROXY / ALL_PROXY, honoring NO_PROXY (as httpx does)."""
    parsed = urlparse(url)
    proxies = getproxies_environment()
    # Pass the port too: NO_PROXY entries like "localhost:8190" only match host:port.
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    if not proxies or _proxy_bypass(host, proxies):
        return None
    return proxies.get(parsed.scheme) or proxies.get("all")


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _error_message(data: Any, raw: bytes) -> str:
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return str(data["error"].get("message", ""))[:200]
    return raw[:200].decode(errors="replace")
