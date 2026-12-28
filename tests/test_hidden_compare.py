"""Our hidden request to compare must never leave the app worse off than without it (ADR 0008)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_claims_guard import (
    CREATED,
    DONE,
    EVENT_TOOLS,
    MAPPED,
    READ,
    Gateway,
    answer,
    call,
    claim,
    said,
)
from test_claims_guard import request as agent_request
from test_streaming import USAGE, Upstream, parse, running, upstream

from switchyard.claims.guard import COMPARE
from switchyard.spending import CappedPurse, SpendBook, highest_cost_usd

__all__ = ["upstream"]  # A fixture.

LOOKED = agent_request(CREATED, READ, tools=EVENT_TOOLS)  # The agent has read its work back.
CUT = {"completion_tokens": 50}


def compared(payload: dict[str, Any]) -> bool:
    return bool(payload["messages"][-1].get("content") == COMPARE)


def asked(gateway: Gateway) -> list[tuple[str, bool]]:
    """Every call in order: the model, and whether our message was in it."""
    calls = [("m1", p) for _, p, _ in gateway.a.calls] + [("m2", p) for _, p, _ in gateway.b.calls]
    return [(model, compared(payload)) for model, payload in calls]


@pytest.mark.parametrize("stream", [False, True])
async def test_a_refusal_of_our_message_never_reaches_the_app(
    upstream: Upstream, stream: bool
) -> None:
    message = {"role": "assistant", "content": DONE}
    whole = {"id": "c1", "model": "real", "usage": USAGE}
    whole["choices"] = [{"index": 0, "message": message, "finish_reason": "stop"}]
    upstream.script("a", [400], [whole])
    upstream.script("b", [400])
    async with running(upstream, claim_check=MAPPED) as stack:
        async with stack.ask("enforce", **{**LOOKED, "stream": stream}) as response:
            text = (await response.aread()).decode()
        assert response.status_code == 200, text
        found = parse(text)[:-1] if stream else [json.loads(text)]
        choices = [c for e in found for c in e["choices"]]
        parts = [(c.get("delta") or c.get("message") or {}).get("content") for c in choices]
        assert "".join(p or "" for p in parts) == DONE
        assert [compared(r) for r in upstream.requests] == [True, True, False]
        line = stack.log[-1]
        assert line["attempts"] == "up/a=error:400, up/b=error:400, up/a=ok"
        assert (line["status"], line["claim"]) == (200, "no_conflict_found")
        assert (await stack.spent())[0] == 1  # A refused call costs nothing.


async def test_the_check_goes_on_with_the_answer_to_the_apps_own_request() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", 400, said("I've also emailed Kim."), said(DONE))
    gateway.b.script("m2", 400)
    payload = agent_request(CREATED, READ, tools=(*EVENT_TOOLS, "send_email"))
    response = await gateway.post(payload)
    assert answer(response)["content"] == DONE
    assert response.headers["x-switchyard-claim-first"] == "conflict_found"
    assert response.headers["x-switchyard-claim-retries"] == "1"
    assert COMPARE not in json.dumps(gateway.upstream[-1]["messages"])


async def test_one_refusal_and_one_outage_is_not_an_outage() -> None:
    """Without our message, the first model would have answered."""
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", 422, said(DONE))
    gateway.b.script("m2", "timeout")
    response = await gateway.post(LOOKED)
    assert answer(response)["content"] == DONE
    assert asked(gateway) == [("m1", True), ("m1", False), ("m2", True)]


async def test_the_app_gets_the_refusal_of_its_own_request() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", 400, 413)
    gateway.b.script("m2", 400, 422)
    response = await gateway.post(LOOKED)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "upstream_rejected_request"
    assert asked(gateway) == [("m1", True), ("m1", False), ("m2", True), ("m2", False)]


@pytest.mark.parametrize("failure", [500, "timeout", 401])
async def test_an_outage_is_not_waited_for_twice(failure: Any) -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", *[failure] * 9)
    gateway.b.script("m2", *[failure] * 9)
    response = await gateway.post(LOOKED)
    assert response.status_code == 502
    assert asked(gateway) and all(ours for _, ours in asked(gateway))
    assert len(gateway.upstream) == (2 if failure == 500 else 1)


async def test_open_breakers_are_an_outage_too() -> None:
    gateway = Gateway(**MAPPED)
    for target in gateway.config.routes["fast"].targets:
        for _ in range(3):
            await gateway.engine.breaker(target).record_failure()
    response = await gateway.post(LOOKED)
    assert response.status_code == 503
    assert asked(gateway) == []


async def test_both_calls_share_one_deadline() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a._latency = 70.0  # The deadline is 60 s.
    gateway.a.script("m1", 400)
    response = await gateway.post(LOOKED)
    assert response.status_code == 504
    assert asked(gateway) == [("m1", True)]


# --- An answer that is no use -------------------------------------------------------------------


@pytest.mark.parametrize("useless", [said(""), said(None), said("The event was", **CUT)])
async def test_an_empty_or_cut_off_answer_to_our_message_is_replaced(useless: Any) -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", {**useless, "cost": 0.01}, said(DONE, completion_tokens=9, cost=0.02))
    response = await gateway.post({**LOOKED, "max_tokens": 50})
    assert answer(response)["content"] == DONE
    assert claim(response) == ("no_conflict_found", "tool_reported_ok")
    assert response.headers["x-switchyard-cost-usd"] == "0.03000000"
    assert asked(gateway) == [("m1", True), ("m1", False)]


async def test_without_our_message_it_may_be_cut_off_as_well() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", said("One", **CUT), said("Two", **CUT))
    response = await gateway.post({**LOOKED, "max_tokens": 50})
    assert answer(response)["content"] == "Two"
    assert claim(response) == ("unverifiable", "cut_off")
    assert len(gateway.upstream) == 2


async def test_half_an_answer_is_better_than_an_error() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", said("One", **CUT), 500, 500)
    gateway.b.script("m2", 500, 500)
    response = await gateway.post({**LOOKED, "max_tokens": 50})
    assert answer(response)["content"] == "One"
    assert claim(response) == ("unverifiable", "cut_off")


# --- Money --------------------------------------------------------------------------------------


async def test_both_calls_count_toward_the_cap(tmp_path: Path) -> None:
    book = SpendBook(tmp_path / "spending.sqlite3")
    gateway = Gateway(**MAPPED)
    gateway.engine._purse = CappedPurse(book)
    gateway.a.script("m1", said("", cost=0.01), said(DONE, cost=0.02))
    await gateway.post(LOOKED)
    today = book.today()
    assert (today.known_usd, today.held_usd, today.unknown_usd) == (pytest.approx(0.03), 0, 0)
    book.close()


async def test_a_cap_that_only_our_message_exceeds_does_not_stop_the_app(tmp_path: Path) -> None:
    gateway = Gateway(**MAPPED)
    payload = {**LOOKED, "max_tokens": 50}
    target = gateway.config.routes["fast"].targets[0]
    cap = highest_cost_usd(target, payload, 50)
    book = SpendBook(tmp_path / "spending.sqlite3")
    book.set_cap(cap)
    gateway.engine._purse = CappedPurse(book)
    gateway.a.script("m1", said(DONE, completion_tokens=9, cost=0.0))
    response = await gateway.post(payload)
    assert answer(response)["content"] == DONE
    assert asked(gateway) == [("m1", False)]
    book.close()


async def test_an_error_lists_the_calls_before_it() -> None:
    """A second item must not be made because of us, so here an error is all that is left."""
    gateway = Gateway(**MAPPED)
    again = call("create_event", {"title": "Review"}, "again")
    gateway.a.script("m1", said(None, again), "timeout")
    gateway.b.script("m2", "timeout")
    response = await gateway.post(LOOKED)
    assert response.status_code == 502
    assert len(response.json()["error"]["attempts"]) == 3
