"""The providers' prompt cache: when Claude's is turned on, and what it costs (ADR 0012)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest
from conftest import Harness, chat, make_config
from test_passthrough import MARK, call, in_order, tool, whole
from test_streaming import USAGE, Upstream, piece, running, until, upstream

from switchyard.accounting import MemoryLedger, prompt_cache_saving_usd, request_cost_usd
from switchyard.cache import cache_key
from switchyard.claims.model_extractor import ModelExtractor
from switchyard.claims.record import ToolRoles, build_record
from switchyard.config import ProviderConfig, Target, load_config
from switchyard.engine import RequestContext
from switchyard.prompt_cache import CLAUDE_MARK, asks_for_long_cache, marked
from switchyard.providers.base import Usage, usage_from_body
from switchyard.spending import CappedPurse, SpendBook, highest_cost_usd, prompt_ceiling

__all__ = ["upstream"]  # A fixture.

OPENROUTER = ProviderConfig(kind="openai", base_url="https://openrouter.ai/api/v1")
STARTER = load_config("src/switchyard/templates/openrouter.yaml")
TARGETS = {t.model: t for route in STARTER.routes.values() for t in route.targets}
HAIKU, SONNET = TARGETS["anthropic/claude-haiku-5.5"], TARGETS["anthropic/claude-sonnet-5.6"]
ASTRA = TARGETS["openai/gpt-6.3-astra"]
USER = {"role": "user", "content": "Hi"}
ANSWER = {"role": "assistant", "content": "Hello"}


# --- When the mark is added ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "request_",
    [
        {"messages": [USER], "tools": [tool("f")]},
        {"messages": [USER, ANSWER, USER]},
        {"messages": [USER, {"role": "tool", "tool_call_id": "c1", "content": "ok"}]},
    ],
)
def test_a_conversation_that_may_go_on_is_marked(request_: dict[str, Any]) -> None:
    before = json.dumps(request_)
    assert marked(request_, OPENROUTER, SONNET) == {**request_, "cache_control": CLAUDE_MARK}
    assert json.dumps(request_) == before
    assert marked(request_, OPENROUTER, ASTRA) is request_


def in_content(name: str, value: Any = CLAUDE_MARK) -> dict[str, Any]:
    text = {"type": "text", "text": "Long instructions", name: value}
    return {"messages": [{"role": "system", "content": [text]}, USER, ANSWER, USER]}


TALK = {"messages": [USER, ANSWER, USER]}


@pytest.mark.parametrize(
    "request_",
    [
        pytest.param({"messages": [USER]}, id="one question"),
        pytest.param(
            {"messages": [{"role": "system", "content": "Always the same."}, USER], "tools": []},
            id="a fixed instruction and a new question",
        ),
        pytest.param({**TALK, "cache_control": MARK}, id="own mark on the request"),
        pytest.param({**TALK, "cache_control": None}, id="turned off by the app"),
        pytest.param(in_content("cache_control"), id="own mark in a message"),
        pytest.param(in_content("prompt_cache_breakpoint", {}), id="own mark for GPT"),
        pytest.param({**TALK, "prompt_cache_options": {"mode": "explicit"}}, id="own options"),
        pytest.param(
            {"messages": [USER], "tools": [{**tool("f"), "cache_control": MARK}]},
            id="own mark on a tool",
        ),
        pytest.param(
            {
                "messages": [USER],
                "tools": [{"type": "function", "function": {"name": "f", "cache_control": MARK}}],
            },
            id="own mark inside a tool",
        ),
    ],
)
def test_no_mark_is_added(request_: dict[str, Any]) -> None:
    assert marked(request_, OPENROUTER, SONNET) is request_


def test_a_tool_parameter_with_the_name_of_a_mark_is_not_one() -> None:
    properties = {"cache_control": {"type": "string", "ttl": "1h"}}
    odd = {"name": "http_get", "parameters": {"type": "object", "properties": properties}}
    request_ = {"messages": [USER], "tools": [{"type": "function", "function": odd}, "nonsense"]}
    assert marked(request_, OPENROUTER, SONNET)["cache_control"] == CLAUDE_MARK
    assert not asks_for_long_cache(request_)


@pytest.mark.parametrize(
    ("address", "setting", "marks"),
    [
        ("https://openrouter.ai/api/v1", None, True),
        ("https://eu.openrouter.ai/api/v1", None, True),
        ("https://openrouter.ai/api/v1", False, False),
        ("https://api.example.com/v1", None, False),
        ("https://openrouter.ai.example.com/v1", None, False),
        ("https://notopenrouter.ai/v1", None, False),
        ("http://127.0.0.1:9000/v1", True, True),
    ],
)
def test_only_openrouter_unless_the_config_says_otherwise(
    address: str, setting: bool | None, marks: bool
) -> None:
    provider = ProviderConfig(kind="openai", base_url=address, claude_cache_marks=setting)
    assert provider.marks_claude is marks


async def test_our_own_small_calls_are_not_marked() -> None:
    asked: list[dict[str, Any]] = []
    request_ = chat(tools=[tool("f")])

    async def ask(request_: dict[str, Any]) -> dict[str, Any]:
        asked.append(request_)
        return {"choices": [{"message": {"content": '{"claims": []}'}}]}

    await ModelExtractor(ask, "small").extract(
        "Done.", build_record(request_, ToolRoles(frozenset(), {}))
    )
    assert marked(asked[0], OPENROUTER, HAIKU) is asked[0]


# --- Over several steps, over real sockets ------------------------------------------------------


def claude_first(up: Upstream, **provider: Any) -> dict[str, Any]:
    models = ("anthropic/claude-sonnet-5.6", "openai/gpt-6.2-sol")
    targets = [
        {"provider": "up", "model": m, "input_per_mtok": 1, "output_per_mtok": 2} for m in models
    ]
    up_ = {"kind": "openai", "base_url": up.url, "claude_cache_marks": True, **provider}
    return {"providers": {"up": up_}, "routes": {"fast": {"targets": targets}}}


@pytest.mark.parametrize("stream", [False, True])
async def test_the_start_of_the_conversation_never_changes(
    upstream: Upstream, stream: bool
) -> None:
    claude, gpt = "anthropic/claude-sonnet-5.6", "openai/gpt-6.2-sol"
    history: list[dict[str, Any]] = [{"role": "system", "content": "Be brief."}, USER]
    tools = [tool("look")]
    answer = [piece("ok"), piece(finish="stop"), {**piece(), "choices": [], "usage": USAGE}]
    script = [*answer, "[DONE]"] if stream else [whole("ok")]
    async with running(upstream, **claude_first(upstream)) as stack:
        for step in range(4):
            if step == 2:
                upstream.script(claude, [503])
                upstream.script(gpt, script)
            else:
                upstream.script(claude, script)
            async with stack.ask(messages=history, tools=tools, stream=stream) as response:
                assert response.status_code == 200
                await response.aread()
            made = call("look", json.dumps({"step": step}), f"c{step}")
            history += [
                {"role": "assistant", "content": None, "tool_calls": [made]},
                {"role": "tool", "tool_call_id": f"c{step}", "content": "nothing"},
            ]
    sent = upstream.requests
    assert [r["model"] == claude for r in sent] == [True, True, True, False, True]
    for one in sent:
        # GPT remembers by itself.
        assert one.get("cache_control") == (CLAUDE_MARK if one["model"] == claude else None)
        assert in_order(one["tools"]) == in_order(tools)
        assert in_order(one["messages"]) == in_order(history[: len(one["messages"])])


async def test_the_apps_own_marks_are_the_only_ones(upstream: Upstream) -> None:
    async with running(upstream, **claude_first(upstream)) as stack:
        upstream.script("anthropic/claude-sonnet-5.6", [whole("ok")])
        async with stack.ask(stream=False, **in_content("cache_control", MARK)) as response:
            await response.aread()
    (sent,) = upstream.requests
    assert "cache_control" not in sent
    assert json.dumps(sent).count("cache_control") == 1


# --- What it costs ------------------------------------------------------------------------------


def cost(target: Target, *counts: int, long: bool = False) -> float:
    usage = Usage(counts[0], counts[1], *counts[2:])
    return round(request_cost_usd(target, usage, {}, long_cache=long)[0] * 1e6, 6)


def test_reading_and_writing_have_their_own_prices() -> None:
    assert cost(SONNET, 1000, 100) == 1000 * 2 + 100 * 10
    assert cost(SONNET, 1000, 100, 0, 0) == 1000 * 2 + 100 * 10
    assert cost(SONNET, 1000, 100, 700, 200) == 100 * 2 + 700 * 0.1 + 200 * 2.5 + 100 * 10
    assert cost(SONNET, 1000, 0, 0, 1000, long=True) == 1000 * 4
    assert cost(HAIKU, 1000, 0, 1000, 0) == 1000 * 0.01  # A tenth. For Sonnet it is a twentieth.
    assert cost(SONNET, 1000, 0, 5000, 5000) == 1000 * 0.1  # Nonsense never costs less than that.


def test_a_long_prompt_has_other_prices_and_cached_tokens_count_toward_it() -> None:
    assert cost(HAIKU, 99_999, 10) == pytest.approx(99_999 * 0.1 + 10 * 0.5)
    assert cost(HAIKU, 100_000, 10) == pytest.approx(100_000 * 0.5 + 10 * 2.5)
    assert cost(HAIKU, 100_000, 10, 90_000, 0) == pytest.approx(
        10_000 * 0.5 + 90_000 * 0.05 + 10 * 2.5
    )
    assert cost(ASTRA, 272_000, 10) == pytest.approx(272_000 * 16 + 10 * 60)


def test_a_config_without_cache_prices_counts_the_full_price() -> None:
    plain = Target(provider="a", model="m", input_per_mtok=1, output_per_mtok=2)
    assert cost(plain, 1000, 10, 900, 100) == 1020


def test_what_the_provider_billed_comes_first() -> None:
    body = {"usage": {"prompt_tokens": 10, "cost": 0.5}}
    assert request_cost_usd(SONNET, usage_from_body(body), body) == (0.5, "provider")


def test_the_first_request_of_a_conversation_costs_more() -> None:
    first = prompt_cache_saving_usd(SONNET, Usage(10_000, 1, 0, 10_000))
    second = prompt_cache_saving_usd(SONNET, Usage(11_000, 1, 10_000, 1000))
    assert first == pytest.approx(-10_000 * 0.5e-6)
    assert second == pytest.approx((10_000 * 1.9 - 1000 * 0.5) * 1e-6)


@pytest.mark.parametrize(
    ("details", "cached", "written"),
    [
        (None, None, None),
        ({}, None, None),
        ("odd", None, None),
        ({"cached_tokens": None}, None, None),
        ({"cached_tokens": True}, None, None),
        ({"cached_tokens": 0}, 0, None),
        ({"cached_tokens": 5, "cache_write_tokens": 7}, 5, 7),
    ],
)
def test_not_reported_is_not_zero(details: Any, cached: int | None, written: int | None) -> None:
    usage = usage_from_body({"usage": {"prompt_tokens": 10, "prompt_tokens_details": details}})
    assert (usage.cached_tokens, usage.cache_write_tokens) == (cached, written)


def test_every_starter_model_has_cache_prices() -> None:
    for model, target in TARGETS.items():
        for prices in filter(None, (target, target.long_prompt)):
            assert prices.cache_read_per_mtok is not None, model
            assert prices.cache_write_per_mtok is not None, model
            assert prices.cache_read_per_mtok < prices.input_per_mtok < prices.cache_write_per_mtok
            if not model.startswith("google/"):
                assert prices.cache_write_long_per_mtok is not None, model


# --- The spending cap ---------------------------------------------------------------------------


@pytest.mark.parametrize("model", TARGETS)
@pytest.mark.parametrize("ttl", [None, "1h", "12h"])
def test_the_cap_holds_at_least_what_any_use_of_the_cache_can_cost(
    model: str, ttl: str | None
) -> None:
    dice = random.Random(7)
    for size in (10, 5_000, 90_000, 260_000, 700_000):
        payload = chat(text="word " * size, cache_control={"type": "ephemeral", "ttl": ttl})
        held = highest_cost_usd(TARGETS[model], payload, answer_tokens=500)
        for _ in range(50):
            prompt = dice.randint(0, prompt_ceiling(payload))
            read = dice.randint(0, prompt)
            usage = Usage(prompt, dice.randint(0, 500), read, dice.randint(0, prompt - read))
            real, _ = request_cost_usd(
                TARGETS[model], usage, {}, long_cache=asks_for_long_cache(payload)
            )
            assert real <= held + 1e-12


def test_what_is_held_for_the_prompt(tmp_path: Path) -> None:
    def held(target: Target, text: str = "word " * 2000, **extra: Any) -> float:
        payload = chat(text=text, **extra)
        return highest_cost_usd(target, payload, 0) / prompt_ceiling(payload) * 1e6

    long = {"cache_control": {"type": "ephemeral", "ttl": "1h"}}
    plain = Target(provider="a", model="m", input_per_mtok=1, output_per_mtok=2)
    assert held(SONNET) == pytest.approx(2.5)
    assert held(SONNET, **long) == pytest.approx(4)
    assert held(ASTRA, prompt_cache_options={"ttl": "12h"}) == pytest.approx(20)
    assert held(HAIKU, "word " * 60_000) == pytest.approx(0.625)  # 150,000 tokens at most.
    assert held(plain) == pytest.approx(1.25)  # An older config: the most that a maker charges.
    assert held(plain, **long) == pytest.approx(2.5)


# --- Counting and showing -----------------------------------------------------------------------


async def test_the_totals_keep_reported_and_not_reported_apart() -> None:
    h = Harness(
        make_config(
            routes={
                "fast": {
                    "targets": [
                        {
                            **{"provider": "a", "model": "m1"},
                            **{"input_per_mtok": 10, "output_per_mtok": 0},
                            **{"cache_read_per_mtok": 1, "cache_write_per_mtok": 12.5},
                        }
                    ]
                }
            },
            auto=None,
        )
    )
    silent = {"prompt_tokens": 500}
    told = {
        "prompt_tokens": 1000,
        "prompt_tokens_details": {"cached_tokens": 600, "cache_write_tokens": 200},
    }
    h.a.script("m1", silent)
    await h.engine.complete(chat(), RequestContext())
    before = (await h.ledger.totals("route"))["fast"]
    assert (before.cached_tokens, before.prompt_cache_saved_usd) == (None, None)
    h.a.script("m1", told, told)
    for _ in range(2):
        await h.engine.complete(chat(), RequestContext())
    after = (await h.ledger.totals("route"))["fast"]
    assert (after.prompt_tokens, after.prompt_tokens_with_cache_report) == (2500, 2000)
    assert (after.cached_tokens, after.cache_write_tokens) == (1200, 400)
    assert after.prompt_cache_saved_usd == pytest.approx(2 * (600 * 9 - 200 * 2.5) / 1e6)
    assert after.cost_usd == pytest.approx((500 * 10 + 2 * (200 * 10 + 600 + 200 * 12.5)) / 1e6)


async def test_a_stream_that_was_left_counts_the_full_price(upstream: Upstream) -> None:
    details = {"cached_tokens": 8, "cache_write_tokens": 0}
    usage = {**USAGE, "prompt_tokens_details": details}
    async with running(upstream) as stack:
        assert isinstance(stack.ledger, MemoryLedger)
        upstream.script(
            "a", [piece("Hel"), 5.0], [piece("Hel"), {**piece(finish="length"), "usage": usage}]
        )
        async with stack.ask(tools=[tool("f")]) as response:
            async for _ in response.aiter_lines():
                break
        await until(lambda: stack.log)
        total = (await stack.ledger.totals("route"))["fast"]
        assert total.cost_usd >= total.prompt_tokens * 1e-6 > 0
        assert (total.cached_tokens, total.prompt_cache_saved_usd) == (None, None)
        assert "cached_tokens" not in stack.log[0]
        await stack.read()
        line = stack.log[1]
        assert (line["cached_tokens"], line["prompt_tokens"], line["cut_off"]) == (8, 10, True)


async def test_a_stream_that_was_left_stays_on_the_cap(book_path: Path) -> None:
    book = SpendBook(book_path)
    hold = CappedPurse(book).hold(SONNET, chat(text="word " * 2000, max_tokens=10))
    hold.unknown()
    assert book.today().unknown_usd > 2000 * 2.5e-6
    book.close()


@pytest.fixture
def book_path(tmp_path: Path) -> Path:
    return tmp_path / "spending.sqlite3"


def test_marks_do_not_change_which_saved_answer_fits() -> None:
    plain = chat(temperature=0)
    for extra in ({"cache_control": MARK}, {"session_id": "s1"}, {"prompt_cache_key": "k"}):
        assert cache_key("fast", {**plain, **extra}) == cache_key("fast", plain)
    assert cache_key("fast", {**plain, "seed": 1}) != cache_key("fast", plain)
