"""The OpenAI-compatible provider against a real local HTTP server (integration, not mocks)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
from aiohttp import web
from conftest import chat

from switchyard.providers import Disposition, OpenAICompatProvider, ProviderError

Handler = Callable[[web.Request], Any]


class Upstream:
    def __init__(self) -> None:
        self.handler: Handler = lambda r: web.json_response(OK_BODY)
        self.requests: list[tuple[dict[str, str], dict[str, Any]]] = []
        self.url = ""

    async def _handle(self, request: web.Request) -> web.StreamResponse:
        self.requests.append((dict(request.headers), await request.json()))
        result = self.handler(request)
        return await result if asyncio.iscoroutine(result) else result  # type: ignore[no-any-return]


OK_BODY = {
    "choices": [{"message": {"role": "assistant", "content": "x"}}],
    "usage": {"prompt_tokens": 3, "completion_tokens": 4, "cost": 0.01},
}


@pytest.fixture
async def upstream() -> AsyncIterator[Upstream]:
    up = Upstream()
    app = web.Application()
    app.router.add_post("/v1/chat/completions", up._handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    up.url = f"http://127.0.0.1:{port}/v1/"
    yield up
    await runner.cleanup()


@pytest.fixture
async def provider(upstream: Upstream) -> AsyncIterator[OpenAICompatProvider]:
    p = OpenAICompatProvider("or", base_url=upstream.url, api_key="k")
    yield p
    await p.aclose()


async def test_sends_model_key_and_passthrough_fields(
    upstream: Upstream, provider: OpenAICompatProvider
) -> None:
    result = await provider.chat(chat(tools=[{"type": "function"}]), model="up/m", timeout_s=5)
    headers, sent = upstream.requests[0]
    assert headers["Authorization"] == "Bearer k"
    assert sent["model"] == "up/m"
    assert sent["tools"] == [{"type": "function"}]
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (3, 4)
    assert result.body["usage"]["cost"] == 0.01


@pytest.mark.parametrize(
    ("status", "disposition"),
    [
        (429, Disposition.RETRY),
        (500, Disposition.RETRY),
        (503, Disposition.RETRY),
        (401, Disposition.FAILOVER),
        (402, Disposition.FAILOVER),
        (403, Disposition.FAILOVER),
        (400, Disposition.REJECTED),
        (404, Disposition.REJECTED),
        (413, Disposition.REJECTED),
        (422, Disposition.REJECTED),
    ],
)
async def test_http_errors_are_classified(
    upstream: Upstream, provider: OpenAICompatProvider, status: int, disposition: Disposition
) -> None:
    upstream.handler = lambda r: web.json_response({"error": {"message": "nope"}}, status=status)
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="m", timeout_s=5)
    assert err.value.disposition is disposition
    assert err.value.status == status
    assert "nope" in str(err.value)


async def test_non_json_error_bodies_are_reported(
    upstream: Upstream, provider: OpenAICompatProvider
) -> None:
    upstream.handler = lambda r: web.Response(text="<html>bad gateway</html>", status=502)
    with pytest.raises(ProviderError, match="bad gateway"):
        await provider.chat(chat(), model="m", timeout_s=5)


async def test_slow_upstream_times_out_and_fails_over(
    upstream: Upstream, provider: OpenAICompatProvider
) -> None:
    async def slow(request: web.Request) -> web.Response:
        await asyncio.sleep(1)
        return web.json_response(OK_BODY)

    upstream.handler = slow
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="m", timeout_s=0.1)
    assert err.value.disposition is Disposition.FAILOVER
    assert "timed out" in str(err.value)


async def test_connection_refused_is_retryable() -> None:
    p = OpenAICompatProvider("dead", base_url="http://127.0.0.1:1/v1", api_key=None)
    with pytest.raises(ProviderError) as err:
        await p.chat(chat(), model="m", timeout_s=2)
    assert err.value.disposition is Disposition.RETRY
    await p.aclose()


async def test_200_without_choices_is_retryable(
    upstream: Upstream, provider: OpenAICompatProvider
) -> None:
    upstream.handler = lambda r: web.json_response({"error": {"code": 502}})
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="m", timeout_s=5)
    assert err.value.disposition is Disposition.RETRY


@pytest.mark.parametrize(
    ("env", "url", "expected"),
    [
        ({}, "https://openrouter.ai/api/v1/chat/completions", None),
        ({"HTTPS_PROXY": "http://proxy:3128"}, "https://openrouter.ai/x", "http://proxy:3128"),
        ({"HTTP_PROXY": "http://proxy:3128"}, "https://openrouter.ai/x", None),
        ({"ALL_PROXY": "http://proxy:3128"}, "https://openrouter.ai/x", "http://proxy:3128"),
        (
            {"HTTPS_PROXY": "http://proxy:3128", "NO_PROXY": "openrouter.ai"},
            "https://openrouter.ai/x",
            None,
        ),
        (  # Port-qualified exclusion.
            {"HTTP_PROXY": "http://proxy:3128", "NO_PROXY": "localhost:8190"},
            "http://localhost:8190/v1/chat/completions",
            None,
        ),
        (  # A different port is still proxied.
            {"HTTP_PROXY": "http://proxy:3128", "NO_PROXY": "localhost:8190"},
            "http://localhost:9000/v1/chat/completions",
            "http://proxy:3128",
        ),
    ],
)
def test_env_proxy_follows_the_standard_variables(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], url: str, expected: str | None
) -> None:
    from switchyard.providers.openai_compat import env_proxy

    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert env_proxy(url) == expected


async def test_requests_go_through_the_configured_proxy(
    upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real forward proxy in front of the upstream sees the request."""
    from aiohttp import web as _web

    seen: list[str] = []

    async def forward(request: _web.Request) -> _web.StreamResponse:
        seen.append(str(request.url))
        return _web.json_response(OK_BODY)

    app = _web.Application()
    app.router.add_route("*", "/{tail:.*}", forward)
    runner = _web.AppRunner(app)
    await runner.setup()
    site = _web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{port}")
    provider = OpenAICompatProvider("or", base_url="http://upstream.invalid/v1", api_key="k")
    try:
        await provider.chat(chat(), model="m", timeout_s=5)
    finally:
        await provider.aclose()
        await runner.cleanup()
    assert seen == ["http://upstream.invalid/v1/chat/completions"]
