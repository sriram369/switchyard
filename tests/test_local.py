"""What `switchyard start` serves, over real sockets: the guard against websites, the status page,
the spending cap with streams that are cut off, and errors that say what to do."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from aiohttp import web
from conftest import chat
from fake_openrouter import BROKE, GOOD, FakeOpenRouter

from switchyard.config import parse_config
from switchyard.spending import SpendBook
from switchyard.start import local_app, take_port

WRONG = "sk-or-wrong-key-12345"


def config_text(base_url: str) -> str:
    text = files("switchyard.templates").joinpath("openrouter.yaml").read_text()
    return text.replace("https://openrouter.ai/api/v1", base_url)


class Running:
    def __init__(self, upstream: FakeOpenRouter, book: SpendBook, port: int) -> None:
        self.up = upstream
        self.book = book
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.http = httpx.AsyncClient(base_url=self.url, timeout=10)

    async def ask(self, model: str = "fast", **extra: Any) -> httpx.Response:
        return await self.http.post("/v1/chat/completions", json=chat(model, **extra))

    async def raw(self, request: str) -> tuple[int, str]:
        """Exactly these header lines, as httpx would not send them."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(request.replace("\n", "\r\n").encode())
        await writer.drain()
        answer = (await asyncio.wait_for(reader.read(), 5)).decode(errors="replace")
        writer.close()
        return int(answer.split()[1]), answer

    async def data(self) -> dict[str, Any]:
        return dict((await self.http.get("/status/data.json")).json())


@asynccontextmanager
async def started(tmp_path: Path, key: str = GOOD, offline: bool = False) -> AsyncIterator[Running]:
    upstream = FakeOpenRouter()
    runner = web.AppRunner(upstream.app, handler_cancellation=True)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    up_port = runner.addresses[0][1]
    if offline:
        await site.stop()
    config = parse_config(config_text(f"http://127.0.0.1:{up_port}/api/v1"))
    book = SpendBook(tmp_path / "spending.sqlite3")
    listener = take_port(0)
    port = listener.getsockname()[1]
    app = local_app(config, {"openrouter": key}, book, port=port, simulated=False)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    await until(lambda: server.started)
    running = Running(upstream, book, port)
    try:
        yield running
    finally:
        await running.http.aclose()
        server.should_exit = True
        await task
        await runner.cleanup()


@pytest.fixture
async def gateway(tmp_path: Path) -> AsyncIterator[Running]:
    async with started(tmp_path) as running:
        yield running


async def until(condition: Callable[[], Any]) -> None:
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise TimeoutError


# --- other websites -----------------------------------------------------------------------------

PATHS = ["/", "/status/data.json", "/status/page.js", "/v1/models", "/v1/usage", "/healthz"]
EVIL = "https://evil.example"


async def test_programs_and_our_own_page_are_let_in(gateway: Running) -> None:
    for path in PATHS:
        assert (await gateway.http.get(path)).status_code == 200, path
    for name in ("localhost", "127.0.0.1", "[::1]", "LocalHost"):
        host = f"{name}:{gateway.port}"
        ours = {"host": host, "origin": f"http://{host.lower()}", "sec-fetch-site": "same-origin"}
        assert (await gateway.http.get("/status/data.json", headers=ours)).status_code == 200
    typed_by_hand = {"sec-fetch-site": "none", "sec-fetch-mode": "navigate"}
    assert (await gateway.http.get("/", headers=typed_by_hand)).status_code == 200
    assert (await gateway.ask()).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": EVIL},
        {"origin": "null"},  # A sandboxed frame or a local file.
        {"origin": "http://localhost:3000"},  # Another program's page on this computer.
        {"origin": "https://127.0.0.1:{port}"},
        {"origin": "http://127.0.0.1:{port}.evil.example"},
        {"origin": ""},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
        {"host": "evil.example"},  # DNS rebinding: evil.example now points to 127.0.0.1.
        {"host": "evil.example:{port}"},
        {"host": "127.0.0.1"},
        {"host": "127.0.0.1:1"},
        {"host": "127.0.0.1:{port}@evil.example"},
        {"host": "localhost.evil.example:{port}"},
    ],
)
async def test_websites_are_refused_everywhere(gateway: Running, headers: dict[str, str]) -> None:
    sent = {k: v.replace("{port}", str(gateway.port)) for k, v in headers.items()}
    for path in PATHS:
        answer = await gateway.http.get(path, headers=sent)
        assert answer.status_code == 403, path
        assert answer.json()["error"]["code"] == "not_local"
        assert "access-control-allow-origin" not in answer.headers
    body = json.dumps(chat())
    for kind in ("application/json", "text/plain", "application/x-www-form-urlencoded"):
        answer = await gateway.http.post(
            "/v1/chat/completions", content=body, headers={**sent, "content-type": kind}
        )
        assert answer.status_code == 403
    assert gateway.up.requests == []
    assert gateway.book.today().counted_usd == 0


async def test_a_browser_asking_for_permission_gets_none(gateway: Running) -> None:
    asking = {
        "origin": EVIL,
        "access-control-request-method": "POST",
        "access-control-request-private-network": "true",
    }
    answer = await gateway.http.options("/v1/chat/completions", headers=asking)
    assert answer.status_code == 403
    assert not [name for name in answer.headers if name.startswith("access-control")]


async def test_missing_and_double_hosts_are_refused(gateway: Running) -> None:
    ours = f"Host: 127.0.0.1:{gateway.port}"
    end = "Connection: close\n\n"
    assert (await gateway.raw(f"GET /healthz HTTP/1.1\n{ours}\n{end}"))[0] == 200
    assert (await gateway.raw(f"GET /healthz HTTP/1.0\n{end}"))[0] in (400, 403)
    double = f"GET /healthz HTTP/1.1\n{ours}\nHost: evil.example\n{end}"
    assert (await gateway.raw(double))[0] in (400, 403)
    whole = f"GET http://evil.example/healthz HTTP/1.1\nHost: evil.example\n{end}"
    assert (await gateway.raw(whole))[0] in (400, 403)
    upgrade = "Connection: Upgrade\nUpgrade: websocket\nSec-WebSocket-Version: 13"
    socket = f"GET / HTTP/1.1\n{ours}\n{upgrade}\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\n\n"
    assert (await gateway.raw(socket))[0] == 403


async def test_it_only_listens_on_this_computer(gateway: Running) -> None:
    listener = take_port(0)
    assert listener.getsockname()[0] == "127.0.0.1"
    listener.close()


async def test_no_page_loads_anything_from_elsewhere(gateway: Running) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):  # FastAPI's pages use a script server.
        assert (await gateway.http.get(path)).status_code == 404
    page = await gateway.http.get("/")
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "unsafe" not in policy
    assert page.headers["x-frame-options"] == "DENY"
    links = re.findall(r'(?:src|href)="([^"]+)"', page.text)
    css = (await gateway.http.get("/status/page.css")).text
    links += re.findall(r"url\(([^)]+)\)", css)
    assert len(links) == 5
    for link in links:
        assert link.startswith("/status/")
        assert (await gateway.http.get(link)).status_code == 200
    assert not re.search(r"\son\w+=|style=|<script>", page.text)


# --- the status page ----------------------------------------------------------------------------


async def test_the_page_shows_what_happened_but_no_messages(gateway: Running) -> None:
    secret = "my private question"
    saved = chat(text=secret, temperature=0)
    for _ in range(2):
        await gateway.http.post("/v1/chat/completions", json=saved)
    claim = {"x-switchyard-verify": "observe"}
    await gateway.http.post("/v1/chat/completions", json=chat(text=secret), headers=claim)
    await gateway.ask("nonsense")
    data = await gateway.data()
    unknown, checked, hit, miss = data["recent"]
    assert (miss["target"], miss["cost_usd"], miss["cache"]) == (
        "openrouter/anthropic/claude-haiku-5.5", 0.002, "miss",
    )  # fmt: skip
    assert (hit["cache"], hit["cost_usd"]) == ("hit", 0)
    assert checked["claim"] == "none"
    assert unknown["status"] == 404
    assert "auto, best, fast, smart" in unknown["problem"]
    assert data["since_start"] == {
        "answers": 3, "saved_answers": 1, "saved_usd": 0.002, "cost_usd": 0.004, "failed": 1,
        "prompt_cache": {"read_tokens": None, "of_tokens": 0, "saved_usd": None},
    }  # fmt: skip
    assert data["today"]["known_usd"] == pytest.approx(0.004)
    for hidden in (secret, "Hello from the fake", GOOD):
        assert hidden not in json.dumps(data)


async def test_the_page_shows_the_prompt_cache_and_answers_that_were_cut_off(
    gateway: Running,
) -> None:
    await gateway.ask()
    nothing_said = (await gateway.data())["since_start"]["prompt_cache"]
    assert nothing_said == {"read_tokens": None, "of_tokens": 0, "saved_usd": None}
    gateway.up.prompt_cache = {"cached_tokens": 6_000, "cache_write_tokens": 1_000}
    gateway.up.finish = "length"
    await gateway.ask()
    await gateway.ask(stream=True)
    await until(lambda: not gateway.book.today().held_usd)
    data = await gateway.data()
    for row in data["recent"][:2]:
        assert (row["cached_tokens"], row["prompt_tokens"], row["cut_off"]) == (6_000, 10_000, True)
    assert "cut_off" not in data["recent"][2]
    cache = data["since_start"]["prompt_cache"]
    assert (cache["read_tokens"], cache["of_tokens"]) == (12_000, 20_000)
    assert cache["saved_usd"] == pytest.approx(2 * (6_000 * 0.09 - 1_000 * 0.025) / 1e6)


async def test_only_the_last_requests_are_kept(gateway: Running) -> None:
    await asyncio.gather(*(gateway.ask("nonsense") for _ in range(120)))
    assert len((await gateway.data())["recent"]) == 100


# --- the cap ------------------------------------------------------------------------------------


async def stream(gateway: Running, pieces: int | None = None) -> str:
    """Read a stream, or hang up after some pieces."""
    body = chat("smart", stream=True)
    text = ""
    async with gateway.http.stream("POST", "/v1/chat/completions", json=body) as answer:
        assert answer.status_code == 200
        async for line in answer.aiter_lines():
            text += line
            if pieces is not None and text.count("data:") >= pieces:
                break
    return text


async def test_a_complete_stream_counts_what_it_cost(gateway: Running) -> None:
    assert "[DONE]" in await stream(gateway)
    await until(lambda: gateway.book.today().known_usd == 0.002)
    assert gateway.book.today().counted_usd == 0.002
    assert gateway.up.requests[0]["max_tokens"] == 16_000


async def test_hanging_up_does_not_make_an_answer_free(gateway: Running) -> None:
    gateway.up.wait_s = 0.2
    await stream(gateway, pieces=2)  # After the first words.
    await until(lambda: gateway.book.today().unknown_usd)
    assert gateway.book.today().unknown_usd == pytest.approx(0.16, abs=0.001)
    gateway.up.think_s = 5  # Before the first word.
    waiting = asyncio.create_task(gateway.ask("smart", stream=True))
    await until(lambda: gateway.book.today().held_usd)
    waiting.cancel()
    await until(lambda: len(gateway.up.requests) == 2 and not gateway.book.today().held_usd)
    assert gateway.book.today().unknown_usd == pytest.approx(0.32, abs=0.002)
    assert (await gateway.data())["today"]["unknown_usd"] == pytest.approx(0.32, abs=0.002)


async def test_a_stream_without_a_reported_cost_counts_high(gateway: Running) -> None:
    gateway.up.report_usage = False
    await stream(gateway)
    await until(lambda: gateway.book.today().unknown_usd > 0.15)


async def test_many_streams_at_once_stay_under_the_cap(gateway: Running) -> None:
    gateway.up.wait_s, gateway.up.cost_usd = 0.05, 0.16  # The highest cost, every time.
    answers = await asyncio.gather(*(gateway.ask("smart", stream=True) for _ in range(30)))
    assert sorted({a.status_code for a in answers}) == [200, 429]
    assert len(gateway.up.requests) == 6
    await until(lambda: not gateway.book.today().held_usd)
    assert gateway.book.today().counted_usd == pytest.approx(0.96)


async def test_the_cap_says_what_to_do(gateway: Running) -> None:
    gateway.book.settle(gateway.book.hold(0.95), 0.95)
    refused = await gateway.ask("smart")
    assert refused.status_code == 402
    message = refused.json()["error"]["message"]
    assert "$0.95 of today's $1.00 spending cap is used" in message
    assert "switchyard cap 5" in message
    assert (await gateway.data())["recent"][0]["problem"] == message
    assert (await gateway.ask("fast")).status_code == 200  # A cheaper answer still fits.
    gateway.book.set_cap(5)
    assert (await gateway.ask("smart")).status_code == 200


# --- errors in plain words ----------------------------------------------------------------------


async def test_a_wrong_key_is_named_and_never_repeated(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with started(tmp_path, key=WRONG) as gateway:
        for _ in range(7):  # The last ones find every circuit open.
            answer = await gateway.ask()
            message = answer.json()["error"]["message"]
            assert answer.status_code in (502, 503)
            assert "refused the key" in message
            assert "switchyard key remove" in message
            assert WRONG not in answer.text
        data = json.dumps(await gateway.data())
        assert gateway.book.today().counted_usd == 0
    assert WRONG not in data
    assert "[key]" not in data  # Nothing at all from the provider's message.
    assert WRONG not in caplog.text


async def test_models_that_are_too_slow_are_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("switchyard.config.GatewayConfig.timeout_for", lambda *_: 0.05)
    async with started(tmp_path) as gateway:
        gateway.up.wait_s = 5
        answer = (await gateway.ask()).json()["error"]
        assert "raise timeout_s" in answer["message"]
        assert len(answer["attempts"]) == 3


async def test_no_credit_is_named(tmp_path: Path) -> None:
    async with started(tmp_path, key=BROKE) as gateway:
        assert "no credit left" in (await gateway.ask()).json()["error"]["message"]


async def test_no_internet_is_named(tmp_path: Path) -> None:
    async with started(tmp_path, offline=True) as gateway:
        assert "Is this computer online?" in (await gateway.ask()).json()["error"]["message"]
        assert gateway.book.today().counted_usd == 0


async def test_a_client_key_is_needed_only_if_one_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SWITCHYARD_API_KEYS", "app:0123456789abcdef")
    async with started(tmp_path) as gateway:
        assert (await gateway.ask()).status_code == 401
        gateway.http.headers["authorization"] = "Bearer 0123456789abcdef"
        assert (await gateway.ask()).status_code == 200
        assert (await gateway.data())["recent"][0]["status"] == 200


async def test_the_apps_own_openai_key_goes_nowhere(gateway: Running) -> None:
    gateway.http.headers["authorization"] = "Bearer sk-the-apps-old-openai-key"
    assert (await gateway.ask()).status_code == 200  # The fake accepts only its own keys.
