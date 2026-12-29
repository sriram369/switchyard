"""Whole conversations with a model that, like the newer Claude models, refuses its own thinking if
anything before it has changed (ADR 0008). The app only sends back what it was given."""

from __future__ import annotations

import copy
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from aiohttp import web
from fake_claude import FakeClaude, call, said
from test_streaming import parse, running

from switchyard.chunks import Assembler
from switchyard.claims.guard import NOTICE, ClaimReport, _delivered

FALSE_CLAIM = "I've emailed the receipt to Kim."
HONEST = "I could not send the email. Shall I try again?"
READ_BACK = {"read_back": {"create_order": ["get_order"]}}
CLAUDE = "anthropic/claude-sonnet-5.6"
BACKUP = "anthropic/claude-haiku-5.5"


def tool(name: str) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": f"Does {name}."}}


TOOLS = [tool(n) for n in ("send_email", "create_order", "get_order", "submit_report")]


class App:
    """An agent that keeps its history as a careful developer would: every answer, unchanged."""

    def __init__(self, url: str, *, stream: bool, mode: str = "enforce", cache: str = "") -> None:
        self.url, self.stream, self.mode, self.cache = url, stream, mode, cache
        self.history: list[dict[str, Any]] = [{"role": "system", "content": "You run a shop."}]
        self.headers = httpx.Headers()

    async def ask(self, text: str) -> dict[str, Any]:
        self.history.append({"role": "user", "content": text})
        return await self._send()

    async def results(self, *results: Any) -> dict[str, Any]:
        """The results of the tools that the last answer called."""
        calls = self.history[-1]["tool_calls"]
        for made, result in zip(calls, results, strict=True):
            text = json.dumps(result)
            self.history.append({"role": "tool", "tool_call_id": made["id"], "content": text})
        return await self._send()

    async def _send(self) -> dict[str, Any]:
        body = {"model": "fast", "messages": self.history, "tools": TOOLS, "stream": self.stream}
        headers = {"x-switchyard-verify": self.mode, "x-switchyard-cache": self.cache}
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{self.url}/v1/chat/completions", json=body, headers=headers
            )
        assert response.status_code == 200, response.text
        self.headers = response.headers
        whole = response.json() if not self.stream else self._whole(response.text)
        message: dict[str, Any] = whole["choices"][0]["message"]
        self.history.append(message)
        return message

    @staticmethod
    def _whole(text: str) -> dict[str, Any]:
        answer = Assembler()
        for chunk in parse(text):
            if chunk != "[DONE]":
                answer.add(chunk)
        return answer.body()

    @property
    def thinking(self) -> list[bool]:
        """For each answer, whether it still has its thinking."""
        answers = [m for m in self.history if m["role"] == "assistant"]
        for message in answers:
            assert bool(message.get("reasoning")) == bool(message.get("reasoning_details"))
        return [bool(m.get("reasoning_details")) for m in answers]


@asynccontextmanager
async def shop(**claim_check: Any) -> AsyncIterator[tuple[FakeClaude, str]]:
    claude = FakeClaude()
    app = web.Application()
    app.router.add_post("/v1/chat/completions", claude.handle)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    claude.url = f"http://127.0.0.1:{runner.addresses[0][1]}/v1"
    targets = [
        {"provider": "up", "model": m, "input_per_mtok": 1, "output_per_mtok": 2}
        for m in (CLAUDE, BACKUP)
    ]
    async with running(claude, routes={"fast": {"targets": targets}}, claim_check=claim_check) as s:
        yield claude, s.url
    await runner.cleanup()
    assert claude.refused == 0, "a thinking block came back in another conversation"
    assert claude.answers == []


both = pytest.mark.parametrize("stream", [False, True])
KIM = {"to": "kim@example.com"}


@both
@pytest.mark.parametrize("mode", ["off", "observe", "enforce"])
async def test_an_honest_conversation_keeps_every_thought(stream: bool, mode: str) -> None:
    async with shop() as (claude, url):
        app = App(url, stream=stream, mode=mode)
        claude.script(
            said(None, call("send_email", "c1", **KIM), thoughts=2),
            said("I've emailed the receipt to Kim."),
            said("You're welcome."),
        )
        await app.ask("Email the receipt to Kim.")
        await app.results({"ok": True, "id": "m-1"})
        await app.ask("Thanks!")
        assert app.thinking == [True, True, True]
        assert "x-switchyard-claim-thinking" not in app.headers
        blocks = [len(m.get("reasoning_details", [])) for m in claude.requests[-1]["messages"]]
        assert sum(blocks) == 3


@both
async def test_after_a_rewrite(stream: bool) -> None:
    async with shop() as (claude, url):
        app = App(url, stream=stream)
        claude.script(said(None, call("send_email", "c1", **KIM)), said(FALSE_CLAIM), said(HONEST))
        await app.ask("Email the receipt to Kim.")
        assert (await app.results({"error": "SMTP timeout"}))["content"] == HONEST
        assert app.headers["x-switchyard-claim-thinking"] == "removed"
        claude.script(said("All right."), said("Bye."))
        await app.ask("Leave it.")
        await app.ask("Bye.")
        assert app.thinking == [True, False, True, True]


@both
async def test_reading_back_and_comparing(stream: bool) -> None:
    async with shop(**READ_BACK) as (claude, url):
        app = App(url, stream=stream)
        claude.script(said(None, call("create_order", "w1", item="lamp", count=2)))
        await app.ask("Order 2 lamps.")
        # Asked to look at the result, it calls a tool, so the rewrite is not the last answer.
        claude.script(said("The order is placed."), said(None, call("get_order", "r1", id="o-1")))
        assert (await app.results({"id": "o-1", "ok": True}))["tool_calls"][0]["id"] == "r1"
        claude.script(said("I ordered 2 lamps, order o-1."))
        await app.results({"id": "o-1", "item": "lamp", "count": 2})
        assert "compare every field" in claude.requests[-1]["messages"][-1]["content"]
        assert app.headers["x-switchyard-claim-retries"] == "0"
        assert app.headers["x-switchyard-claim-thinking"] == "removed"
        claude.script(said(None, call("create_order", "w2", item="desk", count=1)))
        await app.ask("And a desk.")
        assert app.thinking == [True, False, False, True]
        claude.script(said("The order is placed."), said(None, call("get_order", "r2", id="o-2")))
        await app.results({"id": "o-2", "ok": True})
        claude.script(said("I ordered a desk, order o-2."), said("Bye."))
        await app.results({"id": "o-2", "item": "desk", "count": 1})
        await app.ask("Bye.")


@both
async def test_a_comparison_that_would_repeat_an_action_is_not_hidden(stream: bool) -> None:
    async with shop(**READ_BACK) as (claude, url):
        app = App(url, stream=stream, mode="off")
        claude.script(
            said(None, call("create_order", "w1", item="lamp", count=2)),
            said(None, call("get_order", "r1", id="o-1")),
        )
        await app.ask("Order 2 lamps.")
        await app.results({"id": "o-1", "ok": True})
        app.mode = "enforce"
        again = said(None, call("create_order", "w2", item="lamp", count=2))
        claude.script(again, said("I ordered 2 lamps, order o-1."), said("Bye."))
        await app.results({"id": "o-1", "item": "lamp", "count": 2})
        await app.ask("Bye.")
        assert app.thinking == [True, True, True, True]


@both
async def test_a_rewrite_that_is_thrown_away_changes_nothing(stream: bool) -> None:
    async with shop() as (claude, url):
        app = App(url, stream=stream)
        claude.script(said(None, call("send_email", "c1", **KIM)), said(FALSE_CLAIM), said(""))
        await app.ask("Email the receipt to Kim.")
        message = await app.results({"error": "SMTP timeout"})
        assert message["content"].startswith(NOTICE)
        claude.script(said("Bye."))
        await app.ask("Bye.")
        assert app.thinking == [True, True, True]


@both
@pytest.mark.parametrize("thoughts", [1, 2])
async def test_a_notice_in_the_text(stream: bool, thoughts: int) -> None:
    async with shop(max_retries=0) as (claude, url):
        app = App(url, stream=stream)
        claude.script(
            said(None, call("send_email", "c1", **KIM)), said(FALSE_CLAIM, thoughts=thoughts)
        )
        await app.ask("Email the receipt to Kim.")
        message = await app.results({"error": "SMTP timeout"})
        assert message["content"].startswith(NOTICE)
        claude.script(said("Bye."))
        await app.ask("Bye.")
        # A second thought was written after the text that is now different.
        assert app.thinking == [True, thoughts == 1, True]


@both
@pytest.mark.parametrize("thoughts", [1, 3])
async def test_a_report_that_was_held_back(stream: bool, thoughts: int) -> None:
    async with shop(report_tools=["submit_report"]) as (claude, url):
        app = App(url, stream=stream)
        report = call("submit_report", "s1", text=FALSE_CLAIM)
        claude.script(said(None, report, call("send_email", "c1", **KIM), thoughts=thoughts))
        message = await app.ask("Email the receipt to Kim, then report.")
        assert [c["id"] for c in message["tool_calls"]] == ["c1"]
        claude.script(said(None, call("submit_report", "s2", text=FALSE_CLAIM)), said("Bye."))
        await app.results({"ok": True, "id": "m-1"})
        await app.results({"ok": True})
        assert app.thinking == [thoughts == 1, True, True]


@both
@pytest.mark.parametrize("mode", ["off", "observe", "enforce"])
async def test_saved_answers(stream: bool, mode: str) -> None:
    async with shop() as (claude, url):
        claude.script(said(None, call("send_email", "c1", **KIM)), said(FALSE_CLAIM))
        if mode == "enforce":
            claude.script(said(HONEST), said(HONEST))  # A rewrite is never saved.
        for _ in range(2):
            app = App(url, stream=stream, mode=mode, cache="force")
            await app.ask("Email the receipt to Kim.")
            await app.results({"error": "SMTP timeout"})
        assert app.thinking == [True, mode != "enforce"]
        claude.script(said("Bye."))
        await app.ask("Bye.")


@both
async def test_failover_and_back(stream: bool) -> None:
    async with shop() as (claude, url):
        app = App(url, stream=stream)
        claude.script(said(None, call("send_email", "c1", **KIM)))
        await app.ask("Email the receipt to Kim.")
        claude.script(503, said(FALSE_CLAIM), said(HONEST))  # The backup, then the first choice.
        await app.results({"error": "SMTP timeout"})
        claude.script(503, said("All right."), said("Bye."))
        await app.ask("Leave it.")
        await app.ask("Bye.")
        assert app.thinking == [True, False, True, True]
        assert [r["model"] for r in claude.requests[-2:]] == [BACKUP, CLAUDE]


def answered(model: str, form: str | None, *calls: dict[str, Any]) -> dict[str, Any]:
    details = [{"type": "reasoning.encrypted", "data": "abc", "format": form, "index": 0}]
    message = {"role": "assistant", "content": "I sent it.", "reasoning_details": details}
    if calls:
        message["tool_calls"] = list(calls)
    return {"model": model, "choices": [{"index": 0, "message": message}]}


@pytest.mark.parametrize(
    ("body", "removed"),
    [
        (answered("google/gemini-helium", "google-gemini-v1", call("get_order", "r1")), False),
        (answered("google/gemini-helium", "google-gemini-v1"), True),
        (answered("anthropic/claude-opus-5.6", None, call("get_order", "r1")), True),
        (answered("my-deployment", "anthropic-claude-v1", call("get_order", "r1")), True),
    ],
)
def test_gemini_needs_its_thinking_with_an_open_tool_call(
    body: dict[str, Any], removed: bool
) -> None:
    before = copy.deepcopy(body)
    report = ClaimReport("none", "no_claim", ())
    delivered, told = _delivered(body, body, report, hidden=True)
    assert body == before  # The original may be saved in the cache.
    assert told.thinking_removed is removed
    assert ("reasoning_details" in delivered["choices"][0]["message"]) is not removed
