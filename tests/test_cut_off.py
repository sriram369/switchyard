"""An answer that reached `max_tokens` is recognized, also when the provider does not say so."""

from __future__ import annotations

import json
from typing import Any

import pytest
from conftest import Harness, chat
from test_claims_guard import FALSE_CLAIM, HONEST, SEND_FAILED, Gateway, answer, claim, said
from test_claims_guard import request as agent_request
from test_streaming import USAGE, Upstream, parse, piece, running, upstream

from switchyard.chunks import is_cut_off
from switchyard.engine import RequestContext
from switchyard.spending import MAX_ANSWER_TOKENS, CappedPurse, SpendBook

__all__ = ["upstream"]  # A fixture.

CALL = {"id": "c1", "type": "function", "function": {"name": "add", "arguments": '{"a": 1}'}}


def body(finish: str | None, tokens: Any, choices: int = 1) -> dict[str, Any]:
    choice = {"index": 0, "message": {}, "finish_reason": finish}
    return {"choices": [choice] * choices, "usage": {"completion_tokens": tokens}}


@pytest.mark.parametrize(
    ("sent", "finish", "tokens", "expected"),
    [
        ({}, "length", 5, True),
        ({}, "stop", 5, False),
        ({"max_tokens": 8192}, "tool_calls", 8192, True),
        ({"max_tokens": 8192}, "tool_calls", 8191, False),
        ({"max_tokens": 8192}, None, 8200, True),
        ({"max_completion_tokens": 100}, "stop", 100, True),
        ({"max_tokens": None, "max_completion_tokens": 100}, "stop", 99, False),
        ({"max_tokens": 100, "n": 2}, "stop", 150, False),  # Of both answers together.
        ({"max_tokens": 100, "n": 2}, "stop", 200, True),
        ({"max_tokens": 0}, "stop", 5, False),
        ({"max_tokens": "100"}, "stop", 100, False),
        ({"max_tokens": 100}, "stop", None, False),
    ],
)
def test_what_counts_as_cut_off(
    sent: dict[str, Any], finish: str | None, tokens: Any, expected: bool
) -> None:
    assert is_cut_off(body(finish, tokens), sent) is expected
    assert is_cut_off({"choices": []}, {"max_tokens": 5}) is False


def whole(finish: str) -> dict[str, Any]:
    message = {"role": "assistant", "content": None, "tool_calls": [CALL]}
    choice = {"index": 0, "message": message, "finish_reason": finish}
    return {"id": "c1", "model": "real", "choices": [choice], "usage": USAGE}


def streamed(finish: str) -> list[Any]:
    last = {**piece(finish=finish), "usage": USAGE}
    return [piece(tool_calls=[{"index": 0, **CALL}]), last, "[DONE]"]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("verify", ["off", "observe", "enforce"])
@pytest.mark.parametrize("limit", ["max_tokens", "max_completion_tokens"])
async def test_the_log_says_so_and_the_app_gets_the_providers_word(
    upstream: Upstream, stream: bool, verify: str, limit: str
) -> None:
    async with running(upstream) as stack:
        for sent, cut in ((USAGE["completion_tokens"], True), (6, False)):
            in_pieces = stream and verify != "enforce"  # `enforce` needs the whole answer first.
            upstream.script("a", streamed("tool_calls") if in_pieces else [whole("tool_calls")])
            async with stack.ask(verify, stream=stream, **{limit: sent}) as response:
                text = (await response.aread()).decode()
            found = parse(text) if stream else [json.loads(text)]
            choices = [c for e in found if isinstance(e, dict) for c in e["choices"]]
            reasons = [c["finish_reason"] for c in choices if c["finish_reason"]]
            assert reasons == ["tool_calls"]
            assert stack.log[-1].get("cut_off", False) is cut


async def test_the_limit_that_the_cap_adds_counts_too(tmp_path: Any) -> None:
    book = SpendBook(tmp_path / "spending.sqlite3")
    harness = Harness()
    harness.engine._purse = CappedPurse(book)
    harness.a.script("m1", {"completion_tokens": MAX_ANSWER_TOKENS})
    done = await harness.engine.complete(chat(), RequestContext())
    assert harness.a.calls[0][1]["max_tokens"] == MAX_ANSWER_TOKENS
    assert done.cut_off
    book.close()


@pytest.mark.parametrize("stream_first", [False, True])
async def test_a_saved_answer_is_still_cut_off(upstream: Upstream, stream_first: bool) -> None:
    async with running(upstream) as stack:
        upstream.script("a", streamed("tool_calls") if stream_first else [whole("tool_calls")])
        for stream in (stream_first, not stream_first):
            async with stack.ask(stream=stream, temperature=0, max_tokens=5) as response:
                await response.aread()
        assert len(upstream.requests) == 1
        assert [line["cut_off"] for line in stack.log] == [True, True]


# --- The claim check ----------------------------------------------------------------------------

SENT = agent_request(
    ("send_email", {"to": "kim@example.com"}, {"id": "m1", "status": "sent"}), tools=("send_email",)
)
TRUE_CLAIM = "I've emailed the receipt to Kim."
CUT = {"completion_tokens": 50}


@pytest.mark.parametrize("mode", ["observe", "enforce"])
@pytest.mark.parametrize("text", [TRUE_CLAIM, "Here is the first part of"])
async def test_half_an_answer_is_never_called_fine(mode: str, text: str) -> None:
    for tokens, expected in ((49, {"no_conflict_found", "none"}), (50, {"unverifiable"})):
        gateway = Gateway()
        gateway.a.script("m1", said(text, completion_tokens=tokens))
        response = await gateway.post({**SENT, "max_tokens": 50}, mode)
        assert claim(response)[0] in expected
        assert (claim(response)[1] == "cut_off") is (tokens == 50)
        assert answer(response)["content"] == text
        assert len(gateway.upstream) == 1


async def test_a_false_claim_in_half_an_answer_is_still_false() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM, **CUT), said(HONEST, completion_tokens=9))
    response = await gateway.post({**SEND_FAILED, "max_tokens": 50})
    assert response.headers["x-switchyard-claim-first"] == "conflict_found"
    assert answer(response)["content"] == HONEST


async def test_half_a_rewrite_is_not_delivered() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM, completion_tokens=9), said(HONEST, **CUT))
    response = await gateway.post({**SEND_FAILED, "max_tokens": 50})
    assert FALSE_CLAIM in answer(response)["content"]
    assert claim(response) == ("conflict_found", "tool_failed")
    assert response.headers["x-switchyard-claim-retries"] == "1"


async def test_work_that_goes_on_is_not_a_report() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(None, CALL, **CUT))
    response = await gateway.post({**SENT, "max_tokens": 50})
    assert claim(response) == ("none", "not_final")
