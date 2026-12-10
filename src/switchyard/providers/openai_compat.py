"""Any upstream that speaks the OpenAI chat completions API: OpenRouter, OpenAI, vLLM, etc.

Uses aiohttp rather than httpx: under 128 concurrent requests httpx's connection pool cut the
gateway to under 300 req/s while the same upstream served 2,400 req/s directly. See
docs/adr/0003-aiohttp-for-upstream-calls.md.
"""

from __future__ import annotations

import json
import os
from typing import Any

import aiohttp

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
                trust_env=True,  # Honor HTTP(S)_PROXY like most HTTP clients do.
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
            raise ProviderError(
                f"{self.name}: {type(exc).__name__}", status=None, disposition=Disposition.RETRY
            ) from exc

        data = _json(raw)
        if status != 200:
            raise ProviderError(
                f"{self.name}: HTTP {status}: {_error_message(data, raw)}",
                status=status,
                disposition=classify_status(status),
            )
        if not isinstance(data, dict) or not data.get("choices"):
            # OpenRouter can return 200 with an error object when the upstream model fails.
            raise ProviderError(
                f"{self.name}: response had no choices: {raw[:200]!r}",
                status=200,
                disposition=Disposition.RETRY,
            )
        return ChatResult(body=data, usage=usage_from_body(data))

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _error_message(data: Any, raw: bytes) -> str:
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return str(data["error"].get("message", ""))[:200]
    return raw[:200].decode(errors="replace")
