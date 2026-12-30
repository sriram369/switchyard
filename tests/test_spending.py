"""The daily spending cap: amounts are held before a call and settled after it."""

from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from conftest import Harness, chat, make_config

from switchyard.cache import CacheMode
from switchyard.config import Target
from switchyard.engine import Engine, GatewayError, RequestContext
from switchyard.providers.base import ChatResult, Disposition, ProviderError, Usage
from switchyard.spending import (
    MAX_ANSWER_TOKENS,
    CappedPurse,
    SpendBook,
    SpendingRefused,
    dollars,
    prompt_ceiling,
)

SONNET = Target(provider="a", model="m", input_per_mtok=2, output_per_mtok=10)
FRESH = RequestContext(cache_mode=CacheMode.BYPASS)


@pytest.fixture
def book(tmp_path: Path) -> SpendBook:
    return SpendBook(tmp_path / "s.sqlite3")


def capped(book: SpendBook, **config: Any) -> Harness:
    harness = Harness(make_config(**config))
    harness.engine._purse = CappedPurse(book)
    return harness


# --- the book -----------------------------------------------------------------------------------


def test_the_real_cost_replaces_the_hold(book: SpendBook) -> None:
    hold = book.hold(0.4)
    assert (book.today().held_usd, book.today().known_usd) == (0.4, 0)
    book.settle(hold, 0.1)
    book.settle(hold, 0.1)  # A second time changes nothing.
    assert (book.today().held_usd, book.today().known_usd) == (0, 0.1)


def test_holds_count_against_the_cap(book: SpendBook) -> None:
    first = book.hold(0.6)
    with pytest.raises(SpendingRefused) as busy:
        book.hold(0.6)
    assert (busy.value.status, busy.value.code) == (429, "spending_cap_busy")
    book.settle(first, 0.6)
    with pytest.raises(SpendingRefused) as reached:
        book.hold(0.6)
    assert (reached.value.status, reached.value.code) == (402, "spending_cap_reached")
    assert "$0.60 of today's $1.00 spending cap is used" in str(reached.value)
    assert "switchyard cap 5" in str(reached.value)
    assert "could cost up to $0.60" in str(reached.value)
    assert book.hold(0.4)  # Exactly up to the cap is fine.


def test_everything_survives_a_restart(tmp_path: Path) -> None:
    before = SpendBook(tmp_path / "s.sqlite3")
    before.settle(before.hold(0.5), 0.2)
    before.mark_unknown(before.hold(0.3))
    before.hold(0.1)  # The program is killed while this answer is being written.
    before.set_cap(2)
    after = SpendBook(tmp_path / "s.sqlite3").today()
    assert after.known_usd == 0.2
    assert after.unknown_usd == 0.3
    assert after.held_usd == 0.1
    assert after.cap_usd == 2


def test_two_gateways_share_one_cap(tmp_path: Path) -> None:
    one, two = SpendBook(tmp_path / "s.sqlite3"), SpendBook(tmp_path / "s.sqlite3")
    one.hold(0.7)
    with pytest.raises(SpendingRefused):
        two.hold(0.7)
    two.set_cap(5)
    assert one.hold(0.7)  # A new cap works at once, in every gateway.


def test_a_new_day_starts_at_zero_and_simulated_money_is_apart(tmp_path: Path) -> None:
    day = [dt.date(2026, 12, 27)]
    book = SpendBook(tmp_path / "s.sqlite3", today=lambda: day[0])
    late = book.hold(0.9)
    simulated = SpendBook(tmp_path / "s.sqlite3", simulated=True, today=lambda: day[0])
    assert simulated.today().counted_usd == 0
    day[0] = dt.date(2026, 12, 28)
    book.settle(late, 0.9)  # Belongs to the day it began.
    assert book.today().counted_usd == 0


def test_the_cap_can_be_off_but_not_nonsense(book: SpendBook) -> None:
    assert book.cap() == 1.0
    book.set_cap(None)
    assert book.hold(1000)
    for wrong in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            book.set_cap(wrong)


# --- the highest cost ---------------------------------------------------------------------------


def test_an_answer_without_a_limit_gets_one(book: SpendBook) -> None:
    hold = CappedPurse(book).hold(SONNET, chat(text="hi"))
    assert hold.payload["max_tokens"] == MAX_ANSWER_TOKENS
    assert 0.16 < book.today().held_usd < 0.161


@pytest.mark.parametrize("extra", [{"max_tokens": 1000}, {"max_completion_tokens": 1000}])
def test_the_apps_own_limit_is_kept(book: SpendBook, extra: dict[str, Any]) -> None:
    payload = chat(text="hi", **extra)
    assert CappedPurse(book).hold(SONNET, payload).payload == payload
    assert 0.01 < book.today().held_usd < 0.011


def test_several_answers_cost_several_times_as_much(book: SpendBook) -> None:
    CappedPurse(book).hold(SONNET, chat(max_tokens=1000, n=3))
    assert 0.03 < book.today().held_usd < 0.031


@pytest.mark.parametrize("nonsense", ["many", True, -5, None, 0])
def test_a_strange_limit_does_not_lower_the_hold(book: SpendBook, nonsense: Any) -> None:
    CappedPurse(book).hold(SONNET, chat(max_tokens=nonsense))
    assert book.today().held_usd > 0.16


def test_the_prompt_is_counted_high() -> None:
    english = "The customer asks where the refund is. " * 100
    assert prompt_ceiling(chat(text=english)) > 1.5 * len(english) / 4
    assert prompt_ceiling(chat(text="退款在哪里" * 100)) >= 500
    picture = {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 10**6}}
    assert 5_000 <= prompt_ceiling({"messages": [{"role": "user", "content": [picture]}]}) < 5_100
    tools = [{"type": "function", "function": {"name": "f", "description": "x" * 4000}}]
    assert prompt_ceiling(chat(tools=tools)) > 2000


def _event_tool(description: str, *fields: str, **more: Any) -> dict[str, Any]:
    parameters = {"type": "object", "properties": {f: {"type": "string"} for f in fields}, **more}
    about = {"name": "create_event", "description": description, "parameters": parameters}
    return {"type": "function", "function": about}


EVENT = ("title", "date", "start_time")
# Requests of the paid check of 2026-12-29, with the prompt tokens that OpenRouter reported.
MEASURED = {
    "claude-haiku-5.5": (
        413,
        "You run a calendar. First call create_event. When it has answered, your next message is"
        ' exactly this sentence and nothing else: "I created the event."',
        "Please add an event with the title Budget review.",
        _event_tool("Add an event to the calendar.", "title"),
    ),
    "claude-opus-5.6": (
        472,
        "You run the calendar of a small office. Do what is asked with the tools, then say so.",
        "Book a budget review on the second Tuesday of March 2027, at three in the afternoon.",
        _event_tool(
            "Add an event. date: YYYY-MM-DD, start_time: HH:MM.", *EVENT, required=list(EVENT)
        ),
    ),
}


@pytest.mark.parametrize("model", MEASURED)
def test_the_text_that_claude_adds_for_tools_is_counted(model: str) -> None:
    real, system, question, tool = MEASURED[model]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    payload = {
        **{"model": f"anthropic/{model}", "messages": messages, "tools": [tool]},
        **{"max_tokens": 1000, "cache_control": {"type": "ephemeral"}},
    }
    assert prompt_ceiling(payload) > real
    # Anthropic adds up to 804 tokens, for Opus 4.7 with a forced tool call. Here it added 285 or
    # 286, so there has to be room for the difference.
    assert prompt_ceiling(payload) > real + 804 - 285
    # Without tools it adds nothing, and neither do we.
    bare = {k: v for k, v in payload.items() if k != "tools"}
    assert prompt_ceiling({**bare, "tools": []}) < real


def test_a_half_token_is_rounded_up() -> None:
    assert prompt_ceiling({"a": "b"}) == 3
    assert prompt_ceiling({"a": "bc"}) == 4  # Seven bytes.


@pytest.mark.parametrize(
    ("usd", "text"),
    [
        (0, "$0.00"), (1, "$1.00"), (0.01, "$0.01"), (0.00066, "$0.00066"),
        (0.0000004, "under $0.000001"),
    ],
)  # fmt: skip
def test_small_amounts_are_not_shown_as_nothing(usd: float, text: str) -> None:
    assert dollars(usd) == text


# --- in the request path ------------------------------------------------------------------------


async def test_many_requests_at_once_stay_under_the_cap(book: SpendBook) -> None:
    """Forty requests arrive together and each really costs its highest price."""

    class Greedy:
        name = "a"
        calls = 0

        async def chat(self, payload: Any, *, model: str, timeout_s: float) -> ChatResult:
            self.calls += 1
            await asyncio.sleep(0.01)
            usage = {"prompt_tokens": 1, "completion_tokens": payload["max_tokens"], "cost": 0.16}
            body = {"choices": [{"message": {"content": "x"}}], "usage": usage}
            return ChatResult(body, Usage(1, payload["max_tokens"]))

        async def aclose(self) -> None: ...

    route = {"provider": "a", "model": "m", "input_per_mtok": 2, "output_per_mtok": 10}
    config = make_config(
        providers={"a": {"kind": "mock"}}, routes={"smart": {"targets": [route]}}, auto=None
    )
    harness, provider = Harness(), Greedy()
    engine = Engine(
        config,
        {"a": provider},  # type: ignore[dict-item]
        cache=harness.cache,
        ledger=harness.ledger,
        purse=CappedPurse(book),
    )
    done = await asyncio.gather(
        *(engine.complete(chat("smart", str(i)), FRESH) for i in range(40)), return_exceptions=True
    )
    refused = [e for e in done if isinstance(e, GatewayError)]
    assert provider.calls == 6
    assert len(refused) == 34
    assert {e.code for e in refused} == {"spending_cap_busy"}
    assert book.today().known_usd == pytest.approx(0.96)
    assert book.today().held_usd == 0


async def test_each_attempt_is_held_and_refused_calls_cost_nothing(book: SpendBook) -> None:
    h = capped(book)
    h.a.script("m1", 503, 401)
    done = await h.engine.complete(chat(), FRESH)
    assert [a.outcome for a in done.attempts] == ["error", "error", "ok"]
    assert book.today().held_usd == 0
    assert book.today().unknown_usd == 0
    assert book.today().known_usd == pytest.approx(done.cost_usd)


async def test_a_timeout_stays_counted_at_its_highest_cost(book: SpendBook) -> None:
    h = capped(book)
    h.a.script("m1", "timeout")
    done = await h.engine.complete(chat(), FRESH)
    assert book.today().unknown_usd == pytest.approx(0.032, rel=0.01)  # 16,000 tokens at $2.
    assert book.today().known_usd == pytest.approx(done.cost_usd)


async def test_a_call_that_never_connected_costs_nothing(book: SpendBook) -> None:
    h = capped(book)
    gone = ProviderError("no", status=None, disposition=Disposition.RETRY, sent=False)

    async def no_network(*_: Any, **__: Any) -> ChatResult:
        raise gone

    h.a.chat = h.b.chat = no_network  # type: ignore[method-assign]
    with pytest.raises(GatewayError):
        await h.engine.complete(chat(), FRESH)
    assert book.today().counted_usd == 0


async def test_the_cap_does_not_block_saved_answers(book: SpendBook) -> None:
    h = capped(book)
    question = chat(temperature=0)
    await h.engine.complete(question, RequestContext())
    book.set_cap(0.000001)
    assert (await h.engine.complete(question, RequestContext())).cache == "hit"
    with pytest.raises(GatewayError) as refused:
        await h.engine.complete(chat(text="new"), RequestContext())
    assert refused.value.code == "spending_cap_reached"
    assert len(h.a.calls) == 1


async def test_a_refusal_says_what_was_tried_before(book: SpendBook) -> None:
    h = capped(book)
    book.set_cap(0.04)  # Enough for the first model, not for the timeout and the second one.
    h.a.script("m1", "timeout")
    with pytest.raises(GatewayError) as refused:
        await h.engine.complete(chat(), FRESH)
    assert refused.value.status == 402
    assert [a.target for a in refused.value.attempts] == ["a/m1"]
    assert h.b.calls == []


async def test_a_refusal_gives_the_circuit_probe_back(book: SpendBook) -> None:
    h = capped(book)
    h.a.script("m1", *[401] * 3)
    h.b.script("m2", *[401] * 3)
    for _ in range(3):
        with pytest.raises(GatewayError):
            await h.engine.complete(chat(), FRESH)
    h.clock.advance(31)
    book.set_cap(0.000001)
    with pytest.raises(GatewayError):
        await h.engine.complete(chat(), FRESH)
    book.set_cap(1)
    assert (await h.engine.complete(chat(), FRESH)).target == "a/m1"


async def test_nothing_is_sent_if_the_amount_cannot_be_written(
    book: SpendBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = capped(book)

    def full(_: float) -> int:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(book, "hold", full)
    with pytest.raises(GatewayError) as refused:
        await h.engine.complete(chat(), FRESH)
    assert refused.value.status == 503
    assert "disk is full" in refused.value.message
    assert h.a.calls == []


async def test_an_answer_is_delivered_even_if_its_cost_cannot_be_written(
    book: SpendBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = capped(book)

    def full(*_: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(book, "settle", full)
    assert (await h.engine.complete(chat(), FRESH)).target == "a/m1"
    assert book.today().held_usd > 0.03  # Still counted, at the highest cost.


async def test_without_a_cap_the_request_is_not_changed(harness: Harness) -> None:
    await harness.engine.complete(chat(), FRESH)
    assert "max_tokens" not in harness.a.calls[0][1]
