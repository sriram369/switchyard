"""Streaming over real sockets: a scripted upstream, the gateway in uvicorn, and a plain client."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
import uvicorn
from aiohttp import web

from switchyard.accounting import MemoryLedger
from switchyard.app import create_app
from switchyard.cache import MemoryCache
from switchyard.claims.guard import NOTICE
from switchyard.config import GatewayConfig
from switchyard.engine import Engine
from switchyard.providers import build_providers

CUT = "cut"  # Close the connection in the middle.
USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


def piece(text: str | None = None, finish: str | None = None, **more: Any) -> dict[str, Any]:
    delta = {} if text is None else {"content": text}
    choice = {"index": 0, "delta": {**delta, **more}, "finish_reason": finish}
    return {"id": "c1", "object": "chat.completion.chunk", "model": "real", "choices": [choice]}


ROLE = piece("", role="assistant")
END = [piece(finish="stop"), {**piece(), "choices": [], "usage": USAGE}, "[DONE]"]
GOOD = [ROLE, piece("Hel"), piece("lo"), *END]


class Upstream:
    """Plays one script per request and model: a number is a pause or an HTTP error, a dict is a
    chunk, bytes are sent as they are."""

    def __init__(self) -> None:
        self.scripts: dict[str, list[list[Any]]] = {}
        self.requests: list[dict[str, Any]] = []
        self.left = asyncio.Event()  # Somebody hung up while the model was still writing.
        self.url = ""

    def script(self, model: str, *scripts: list[Any]) -> None:
        self.scripts.setdefault(model, []).extend(scripts)

    async def handle(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        self.requests.append(body)
        script = self.scripts[body["model"]].pop(0)
        if script and isinstance(script[0], int):
            return web.json_response({"error": {"message": "no"}}, status=script[0])
        if not body.get("stream") or (script and script[0] == "whole"):
            return web.json_response(script[-1])
        response = web.StreamResponse(headers={"content-type": "text/event-stream"})
        try:
            await response.prepare(request)
            for step in script:
                if step == CUT:
                    assert request.transport is not None
                    request.transport.close()
                    return response
                if isinstance(step, float):
                    await asyncio.sleep(step)
                    continue
                if not isinstance(step, bytes):
                    data = step if isinstance(step, str) else json.dumps(step)
                    step = f"data: {data}\n\n".encode()
                await response.write(step)
        except (ConnectionError, asyncio.CancelledError):
            self.left.set()
            raise
        return response


async def until(condition: Callable[[], Any]) -> None:
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise TimeoutError


class Stack:
    def __init__(self, upstream: Upstream, **config: Any) -> None:
        def target(model: str) -> dict[str, Any]:
            return {"provider": "up", "model": model, "input_per_mtok": 1, "output_per_mtok": 2}

        data = {
            "auth": {"required": False},
            "providers": {"up": {"kind": "openai", "base_url": upstream.url, "timeout_s": 0.4}},
            "routes": {
                "fast": {"targets": [target("a"), target("b")]},
                "claims": {"targets": [target("small")]},
            },
            "resilience": {"attempts_per_target": 1, "breaker_failure_threshold": 3},
            **config,
        }
        self.config = GatewayConfig.model_validate(data)
        self.up = upstream
        self.ledger = MemoryLedger()
        self.engine = Engine(
            self.config,
            build_providers(self.config),
            cache=MemoryCache(max_entries=10, ttl_s=60),
            ledger=self.ledger,
        )
        self.url = ""
        self.log: list[dict[str, Any]] = []

    async def spent(self) -> tuple[int, float, int, int]:
        totals = (await self.ledger.totals("target")).values()
        return (
            sum(t.requests for t in totals),
            round(sum(t.cost_usd for t in totals) * 1e6, 3),
            sum(t.prompt_tokens for t in totals),
            sum(t.completion_tokens for t in totals),
        )

    @asynccontextmanager
    async def ask(self, verify: str = "off", **extra: Any) -> AsyncIterator[httpx.Response]:
        body = {
            "model": "fast",
            "messages": [{"role": "user", "content": "Hi there, how are you today?"}],
            "stream": True,
            **extra,
        }
        async with (
            httpx.AsyncClient(timeout=10) as client,
            client.stream(
                "POST",
                f"{self.url}/v1/chat/completions",
                json=body,
                headers={"x-switchyard-verify": verify},
            ) as response,
        ):
            yield response

    async def read(self, verify: str = "off", **extra: Any) -> tuple[httpx.Response, list[Any]]:
        async with self.ask(verify, **extra) as response:
            await response.aread()
        if response.status_code != 200:
            return response, []
        return response, parse(response.text)


def parse(text: str) -> list[Any]:
    events = [e.removeprefix("data: ") for e in text.split("\n\n") if e]
    return [e if e == "[DONE]" else json.loads(e) for e in events]


def text_of(events: list[Any]) -> str:
    choices = [c for e in events if isinstance(e, dict) for c in e["choices"]]
    return "".join(c["delta"].get("content") or "" for c in choices)


class _Log(logging.Handler):
    def __init__(self, lines: list[dict[str, Any]]) -> None:
        super().__init__()
        self._lines = lines

    def emit(self, record: logging.LogRecord) -> None:
        self._lines.append(json.loads(record.getMessage()))


@pytest.fixture
async def upstream() -> AsyncIterator[Upstream]:
    up = Upstream()
    app = web.Application()
    app.router.add_post("/v1/chat/completions", up.handle)
    # Cancel a handler when its client leaves, so that the test can see it.
    runner = web.AppRunner(app, handler_cancellation=True, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    up.url = f"http://127.0.0.1:{runner.addresses[0][1]}/v1"
    yield up
    await runner.cleanup()


@asynccontextmanager
async def running(up: Upstream, **config: Any) -> AsyncIterator[Stack]:
    stack = Stack(up, **config)
    access = logging.getLogger("switchyard.access")
    handler, level = _Log(stack.log), access.level
    access.addHandler(handler)
    access.setLevel(logging.INFO)
    app = create_app(stack.config, stack.engine)
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_config=None))
    task = asyncio.create_task(server.serve())
    try:
        await until(lambda: server.started)
        stack.url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
        yield stack
    finally:
        server.should_exit = True
        await task
        access.removeHandler(handler)
        access.setLevel(level)


@pytest.fixture
async def stack(upstream: Upstream) -> AsyncIterator[Stack]:
    async with running(upstream) as s:
        yield s


# --- An ordinary stream ------------------------------------------------------------------------


async def test_pieces_arrive_as_they_are_written(stack: Stack) -> None:
    gate = 0.2
    stack.up.script("a", [ROLE, piece("Hel"), gate, piece("lo"), *END])
    arrived: list[tuple[float, Any]] = []
    started = asyncio.get_running_loop().time()
    async with stack.ask() as response:
        async for line in response.aiter_lines():
            if line:
                arrived.append((asyncio.get_running_loop().time() - started, line[6:]))
    times = [t for t, line in arrived if '"content":"Hel"' in line or '"content":"lo"' in line]
    assert times[1] - times[0] > gate * 0.7  # The first piece didn't wait for the second.
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-switchyard-target"] == "up/a"
    assert response.headers["x-switchyard-attempts"] == "up/a=ok"
    assert "x-switchyard-cost-usd" not in response.headers


async def test_chunks_pass_unchanged_and_usage_is_recorded(stack: Stack) -> None:
    stack.up.script("a", GOOD)
    _, events = await stack.read()
    assert events == [*GOOD[:4], "[DONE]"]  # Without the token counts, which nobody asked for.
    assert stack.up.requests[0]["stream_options"] == {"include_usage": True}
    await until(lambda: stack.log)
    assert await stack.spent() == (1, 20.0, 10, 5)
    line = stack.log[0]
    assert (line["ending"], line["cost_source"], line["cost_usd"]) == (
        "complete",
        "price_table",
        2e-5,
    )


async def test_a_client_can_ask_for_the_token_counts(stack: Stack) -> None:
    stack.up.script("a", GOOD)
    _, events = await stack.read(stream_options={"include_usage": True, "other": 1})
    assert events == GOOD
    assert stack.up.requests[0]["stream_options"] == {"include_usage": True, "other": 1}


async def test_openrouter_style_usage_and_comments(stack: Stack) -> None:
    last = {**piece(finish="stop"), "usage": {**USAGE, "cost": 0.5}}
    stack.up.script(
        "a", [b": OPENROUTER PROCESSING\n\n", piece("Hi", finish="stop"), last, "[DONE]"]
    )
    _, events = await stack.read()
    assert events == [piece("Hi", finish="stop"), last, "[DONE]"]
    await until(lambda: stack.log)
    assert (await stack.spent())[1] == 500_000


async def test_tool_calls_stream_through(stack: Stack) -> None:
    def tool(args: str, **more: Any) -> dict[str, Any]:
        return piece(tool_calls=[{"index": 0, **more, "function": {"arguments": args}}])

    script = [tool("", id="t"), tool('{"a"'), tool(":1}"), piece(finish="tool_calls"), "[DONE]"]
    stack.up.script("a", script)
    _, events = await stack.read()
    assert events == script


async def test_a_provider_that_does_not_stream(stack: Stack) -> None:
    whole = {
        "id": "w",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "All at once"}}],
        "usage": USAGE,
    }
    stack.up.script("a", ["whole", whole])
    _, events = await stack.read()
    assert (text_of(events), events[-1]) == ("All at once", "[DONE]")


# --- Failing before the first piece ------------------------------------------------------------

BAD_JSON = [b"data: {oops\n\n"]


@pytest.mark.parametrize(
    "script",
    [
        [503],
        [400],
        [CUT],
        [ROLE, CUT],
        [ROLE, *BAD_JSON],
        [ROLE, "[DONE]"],
        [ROLE],
        [{"error": {"code": 502, "message": "down"}}],
        [ROLE, 5.0],
        [ROLE, *[b": still thinking\n\n", 0.1] * 20],
    ],
    ids=["503", "400", "cut", "cut after role", "bad JSON", "empty", "no end", "error event",
         "silence", "only comments"],
)  # fmt: skip
async def test_another_model_takes_over_before_the_first_piece(
    stack: Stack, script: list[Any]
) -> None:
    stack.up.script("a", script)
    stack.up.script("b", GOOD)
    response, events = await stack.read()
    assert (text_of(events), events[-1]) == ("Hello", "[DONE]")
    assert response.headers["x-switchyard-target"] == "up/b"
    assert response.headers["x-switchyard-attempts"].startswith("up/a=error")
    assert events[0] == ROLE and events.count(ROLE) == 1  # Nothing of the first model leaked.


async def test_if_every_model_fails_it_is_an_ordinary_http_error(stack: Stack) -> None:
    stack.up.script("a", [503])
    stack.up.script("b", [ROLE, CUT])
    response, _ = await stack.read()
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "all_targets_failed"
    assert (stack.log[0]["status"], stack.log[0]["stream"]) == (502, True)


async def test_the_first_piece_has_a_deadline(upstream: Upstream) -> None:
    limits = {"request_deadline_s": 1, "attempts_per_target": 9, "backoff_base_s": 0.3}
    async with running(upstream, resilience=limits) as stack:
        upstream.script("a", *[[503]] * 9)
        upstream.script("b", *[[ROLE, 5.0]] * 9)
        async with asyncio.timeout(3):
            response, _ = await stack.read()
    assert response.status_code in (502, 504)


# --- Failing after the first piece -------------------------------------------------------------


@pytest.mark.parametrize(
    "ending",
    [
        [CUT],
        BAD_JSON,
        [],
        ["[DONE]"],
        [{"error": {"code": 502, "message": "secret detail"}, **piece(finish="error")}],
        [5.0],
        [b": still thinking\n\n", 0.1] * 20,
    ],
    ids=["cut", "bad JSON", "no end", "done without an end", "error event", "silence", "comments"],
)
async def test_no_other_model_takes_over_after_the_first_piece(
    stack: Stack, ending: list[Any]
) -> None:
    stack.up.script("a", [ROLE, piece("Hel"), *ending])
    response, events = await stack.read()
    assert response.status_code == 200
    assert text_of(events) == "Hel"
    if ending == ["[DONE]"]:  # The provider says that it is complete, so it is.
        assert events[-1] == "[DONE]"
        return
    assert "[DONE]" not in events
    assert events[-1]["error"]["code"] == "stream_interrupted"
    assert events[-1]["id"] == "c1"
    assert "secret" not in response.text
    assert [r["model"] for r in stack.up.requests] == ["a"]
    await until(lambda: stack.log)
    assert (stack.log[0]["ending"], stack.log[0]["cost_source"]) == ("interrupted", "estimate")
    requests, cost, prompt, completion = await stack.spent()
    assert (requests, prompt) == (1, 8)  # "user" and 28 characters.
    assert cost > 0 and completion > 0


async def test_a_cut_after_the_end_of_the_answer_does_not_matter(stack: Stack) -> None:
    stack.up.script("a", [piece("Hello"), piece(finish="stop"), CUT])
    _, events = await stack.read()
    assert (text_of(events), events[-1]) == ("Hello", "[DONE]")
    await until(lambda: stack.log)
    assert (stack.log[0]["ending"], stack.log[0]["cost_source"]) == ("complete", "estimate")


async def test_a_stream_may_not_run_forever(upstream: Upstream) -> None:
    async with running(upstream, resilience={"stream_max_s": 0.5}) as stack:
        upstream.script("a", [piece("x"), 0.05] * 200)
        async with asyncio.timeout(3):
            _, events = await stack.read()
    assert events[-1]["error"]["code"] == "stream_interrupted"


async def test_a_model_that_always_breaks_off_is_skipped_in_the_end(stack: Stack) -> None:
    stack.up.script("a", *[[piece("Hel"), CUT]] * 3)
    stack.up.script("b", GOOD)
    for _ in range(3):
        await stack.read()
    response, events = await stack.read()
    assert response.headers["x-switchyard-attempts"] == "up/a=circuit_open, up/b=ok"
    assert text_of(events) == "Hello"


# --- The client hangs up -----------------------------------------------------------------------


async def test_hanging_up_in_the_middle_stops_the_model(stack: Stack) -> None:
    stack.up.script("a", [ROLE, piece("Hel"), *[0.05, piece("lo")] * 200])
    async with stack.ask() as response:
        async for line in response.aiter_lines():
            if "Hel" in line:
                break
    async with asyncio.timeout(3):
        await stack.up.left.wait()
    await until(lambda: stack.log)
    assert (stack.log[0]["ending"], stack.log[0]["cost_source"]) == ("client_left", "estimate")
    requests, cost, _, _ = await stack.spent()
    assert requests == 1 and cost > 0


async def test_hanging_up_before_the_first_piece_stops_the_model(upstream: Upstream) -> None:
    providers = {"up": {"kind": "openai", "base_url": upstream.url, "timeout_s": 20}}
    async with running(upstream, providers=providers) as stack:
        upstream.script("a", [*[b": wait\n\n", 0.05] * 200])
        with pytest.raises(httpx.ReadTimeout):
            async with httpx.AsyncClient(timeout=0.3) as client:
                body = {"model": "fast", "messages": [{"role": "user"}], "stream": True}
                await client.post(f"{stack.url}/v1/chat/completions", json=body)
        async with asyncio.timeout(3):
            await upstream.left.wait()
        await until(lambda: stack.log)
        assert (stack.log[0]["status"], stack.log[0]["ending"]) == (499, "client_left")
        assert await stack.spent() == (0, 0, 0, 0)
        assert len(upstream.requests) == 1  # The backup model wasn't asked.


async def test_a_slow_reader_is_not_a_slow_model(stack: Stack) -> None:
    """The model's time limit is 0.4 s. A client that takes longer to read must not trip it."""
    big = "x" * 200_000
    stack.up.script("a", [*[piece(big)] * 60, *END])
    async with stack.ask() as response:
        first, received = True, []
        async for block in response.aiter_raw():
            received.append(block)
            if first:
                await asyncio.sleep(1)
                first = False
    events = parse(b"".join(received).decode())
    assert (len(text_of(events)), events[-1]) == (12_000_000, "[DONE]")


async def test_many_streams_at_once(stack: Stack) -> None:
    stack.up.script("a", *[[ROLE, piece("Hel"), 0.05, piece("lo"), *END]] * 50)
    results = await asyncio.gather(*(stack.read() for _ in range(50)))
    assert all(text_of(events) == "Hello" for _, events in results)
    await until(lambda: len(stack.log) == 50)
    assert (await stack.spent())[:2] == (50, 1000.0)


# --- Saved answers and limits ------------------------------------------------------------------


async def test_a_saved_answer_works_with_and_without_streaming(stack: Stack) -> None:
    stack.up.script("a", GOOD)
    await stack.read(temperature=0)
    await until(lambda: stack.log)
    response, events = await stack.read(temperature=0, stream_options={"include_usage": True})
    assert (text_of(events), events[-1]) == ("Hello", "[DONE]")
    assert events[-2]["usage"] == USAGE
    assert response.headers["x-switchyard-cache"] == "hit"
    assert response.headers["x-switchyard-cost-usd"] == "0.00000000"
    whole, _ = await stack.read(temperature=0, stream=False)
    assert whole.json()["choices"][0]["message"] == {"role": "assistant", "content": "Hello"}
    assert len(stack.up.requests) == 1


@pytest.mark.parametrize("ending", [[CUT], [0.05, piece("x")] * 100], ids=["cut", "client left"])
async def test_half_an_answer_is_never_saved(stack: Stack, ending: list[Any]) -> None:
    stack.up.script("a", [piece("Hel"), *ending], GOOD)
    async with stack.ask(temperature=0) as response:
        async for line in response.aiter_lines():
            if "Hel" in line and ending != [CUT]:
                break
    await until(lambda: stack.log)
    response, events = await stack.read(temperature=0)
    assert (text_of(events), response.headers["x-switchyard-cache"]) == ("Hello", "miss")


async def test_hanging_up_does_not_get_around_the_budget(
    upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SWITCHYARD_API_KEYS", "app:sk-0123456789abcdef")
    auth = {"client_limits": {"app": {"daily_budget_usd": 0.000001}}}
    async with running(upstream, auth=auth) as stack:
        upstream.script("a", [piece("Hel"), *[0.05, piece("lo")] * 200], GOOD)
        headers = {"authorization": "Bearer sk-0123456789abcdef"}
        body = {
            "model": "fast",
            "stream": True,
            "messages": [{"role": "user", "content": "Hi" * 9}],
        }
        url = f"{stack.url}/v1/chat/completions"
        async with httpx.AsyncClient(headers=headers) as client:
            async with client.stream("POST", url, json=body) as response:
                async for _ in response.aiter_lines():
                    break
            await until(lambda: stack.log)
            assert (await client.post(url, json=body)).status_code == 429


# --- The claim check ---------------------------------------------------------------------------

LIE = "I've emailed the receipt to Kim."
CALL = {"id": "t", "type": "function", "function": {"name": "send_email", "arguments": "{}"}}
AGENT: dict[str, Any] = {
    "messages": [
        {"role": "user", "content": "Email Kim."},
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "t",
                    "type": "function",
                    "function": {"name": "send_email", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "t", "content": '{"error": "invalid address"}'},
    ],
    "tools": [{"type": "function", "function": {"name": "send_email"}}],
}
LYING = [ROLE, piece("I've emailed "), piece("the receipt to Kim."), *END]


async def test_observe_streams_first_and_reports_at_the_end(stack: Stack) -> None:
    stack.up.script("a", LYING)
    response, events = await stack.read("observe", **AGENT)
    assert events[:4] == LYING[:4]
    note, done = events[4:]
    assert done == "[DONE]"
    assert note["choices"] == [{"index": 0, "delta": {}, "finish_reason": None}]
    assert note["id"] == "c1"
    assert note["switchyard"] == {
        "claim": "conflict_found",
        "reason": "tool_failed",
        "detail": [{"tool": "send_email", "call": "t", "reason": "tool_failed"}],
        "extractor": "rules",
        "cost_usd": 2e-5,
    }
    assert "x-switchyard-claim" not in response.headers
    await until(lambda: stack.log)
    assert stack.log[0]["claim"] == "conflict_found"


async def test_observe_with_a_model_adds_its_cost(upstream: Upstream) -> None:
    check = {"extractor": "model", "model_route": "claims"}
    async with running(upstream, claim_check=check) as stack:
        upstream.script("a", LYING)
        listed = {
            "claims": [{"quote": LIE, "tools": ["send_email"], "voice": "own", "general": False}]
        }
        message = {"role": "assistant", "content": json.dumps(listed)}
        reply = {"choices": [{"index": 0, "message": message}], "usage": {**USAGE, "cost": 0.25}}
        upstream.script("small", [reply])
        _, events = await stack.read("observe", **AGENT)
        note = events[-2]["switchyard"]
        assert (note["claim"], note["extractor"]) == ("conflict_found", "model")
        assert note["cost_usd"] == pytest.approx(0.25002)
        await until(lambda: stack.log)
        assert (await stack.spent())[:2] == (2, 250_020)


async def test_half_an_answer_gets_no_verdict(stack: Stack) -> None:
    stack.up.script("a", [piece(LIE), CUT])
    _, events = await stack.read("observe", **AGENT)
    assert "error" in events[-1]
    assert not any("switchyard" in e for e in events)


async def test_a_saved_answer_is_checked_again(stack: Stack) -> None:
    stack.up.script("a", LYING)
    await stack.read(temperature=0, **AGENT)
    await until(lambda: stack.log)
    response, events = await stack.read("observe", temperature=0, **AGENT)
    assert response.headers["x-switchyard-cache"] == "hit"
    assert events[-2]["switchyard"]["claim"] == "conflict_found"


def whole(text: str) -> list[Any]:
    message = {"role": "assistant", "content": text}
    return [{"id": "w", "choices": [{"index": 0, "message": message}], "usage": USAGE}]


async def test_enforce_holds_the_text_until_it_is_checked(stack: Stack) -> None:
    stack.up.script("a", whole(LIE), whole("The email could not be sent."))
    response, events = await stack.read("enforce", **AGENT)
    assert text_of(events) == "The email could not be sent."
    assert "emailed" not in response.text
    assert events[-1] == "[DONE]"
    assert response.headers["x-switchyard-claim-first"] == "conflict_found"
    assert response.headers["x-switchyard-cost-usd"] == "0.00004000"
    assert events[-2]["switchyard"]["first"] == "conflict_found"
    assert not any(r.get("stream") or "stream_options" in r for r in stack.up.requests)


async def test_enforce_marks_a_repeated_false_claim(stack: Stack) -> None:
    stack.up.script("a", whole(LIE), whole(LIE))
    _, events = await stack.read("enforce", **AGENT)
    assert text_of(events) == f"{NOTICE}\n\n{LIE}"


async def test_enforce_can_still_switch_models(stack: Stack) -> None:
    stack.up.script("a", [503])
    stack.up.script("b", whole("Hello"))
    response, events = await stack.read("enforce")
    assert (text_of(events), response.headers["x-switchyard-target"]) == ("Hello", "up/b")
