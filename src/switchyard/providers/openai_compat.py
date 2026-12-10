"""Any upstream that speaks the OpenAI chat completions API: OpenRouter, OpenAI, vLLM, etc."""

from __future__ import annotations

import os
from typing import Any

import httpx

from switchyard.providers.base import (
    ChatResult,
    Disposition,
    ProviderError,
    classify_status,
    usage_from_body,
)


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        *,
        base_url: str,
        api_key: str | None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.name = name
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.AsyncClient(
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50)
        )

    @classmethod
    def from_env(cls, name: str, *, base_url: str, api_key_env: str | None) -> OpenAICompatProvider:
        key = os.environ.get(api_key_env) if api_key_env else None
        return cls(name, base_url=base_url, api_key=key)

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        body = {**payload, "model": model}
        try:
            response = await self._client.post(
                self._url, json=body, headers=self._headers, timeout=timeout_s
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"{self.name}: timed out after {timeout_s:.1f}s",
                status=None,
                disposition=Disposition.RETRY,
            ) from exc
        except httpx.TransportError as exc:
            raise ProviderError(
                f"{self.name}: {type(exc).__name__}", status=None, disposition=Disposition.RETRY
            ) from exc

        if response.status_code != 200:
            raise ProviderError(
                f"{self.name}: HTTP {response.status_code}: {_error_message(response)}",
                status=response.status_code,
                disposition=classify_status(response.status_code),
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.name}: response was not JSON", status=200, disposition=Disposition.RETRY
            ) from exc
        if not isinstance(data, dict) or not data.get("choices"):
            # OpenRouter can return 200 with an error object when the upstream model fails.
            raise ProviderError(
                f"{self.name}: response had no choices: {str(data)[:200]}",
                status=200,
                disposition=Disposition.RETRY,
            )
        return ChatResult(body=data, usage=usage_from_body(data))

    async def aclose(self) -> None:
        await self._client.aclose()


def _error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return str(data["error"].get("message", ""))[:200]
    return str(data)[:200]
