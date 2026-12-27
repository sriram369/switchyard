"""What a prompt cache and a thinking model depend on reaches the provider unchanged, and comes back
unchanged, over real sockets."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from test_streaming import USAGE, Upstream, parse, piece, running, upstream

__all__ = ["upstream"]  # A fixture.

MARK = {"type": "ephemeral", "ttl": "1h"}
THOUGHTS = [
    {
        "type": "reasoning.text",
        "text": "First I send it.\n\u00e9",
        "signature": "c2ln+/==",
        "format": "anthropic-claude-v1",
        "index": 0,
    },
    {"type": "reasoning.encrypted", "data": "gAAAAB+/x==", "id": "rs_1", "index": 1},
]
MORE_THOUGHTS = [{"type": "reasoning.text", "text": "Sent?", "signature": "Zm9v", "index": 0}]


def call(name: str, args: str, call_id: str) -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}


def tool(name: str) -> dict[str, Any]:
    parameters = {"type": "object", "properties": {"z": {"type": "string"}, "a": {}}}
    return {"type": "function", "function": {"name": name, "parameters": parameters}}


REQUEST: dict[str, Any] = {
    "model": "fast",
    "cache_control": MARK,
    "session_id": "conversation-7",
    "reasoning": {"effort": "high"},
    "temperature": 1.0,
    "messages": [
        {
            "role": "system",
            "content": [
                {"type": "text", "text": "Long instructions.", "cache_control": MARK},
                {"type": "text", "text": "Short ones."},
            ],
        },
        {"role": "user", "content": "Email the receipt to Kim."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [call("send_email", '{"to":  "kim@example.com"}', "c1")],
            "reasoning": "First I send it.",
            "reasoning_details": THOUGHTS,
        },
        {"role": "tool", "tool_call_id": "c1", "content": '{"error": "SMTP timeout"}'},
    ],
    "tools": [{**tool("send_email"), "cache_control": MARK}],
}


def whole(content: str, **more: Any) -> dict[str, Any]:
    message = {"role": "assistant", "content": content, **more}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    return {"id": "c1", "object": "chat.completion", "choices": [choice], "usage": USAGE}


FALSE_CLAIM = "I've emailed the receipt to Kim."
HONEST = "I could not send the email. Shall I try again?"


def in_order(value: Any) -> str:
    """Unlike ==, this also sees another order of the keys, which changes a cached prefix."""
    return json.dumps(value)


async def ask(url: str, mode: str, stream: bool, **headers: str) -> httpx.Response:
    async with httpx.AsyncClient(timeout=10) as client:
        return await client.post(
            f"{url}/v1/chat/completions",
            json={**REQUEST, "stream": stream},
            headers={"x-switchyard-verify": mode, **headers},
        )


@pytest.mark.parametrize("mode", ["off", "observe", "enforce"])
@pytest.mark.parametrize("stream", [False, True])
async def test_the_request_arrives_as_it_was_sent(
    upstream: Upstream, mode: str, stream: bool
) -> None:
    async with running(upstream) as stack:
        streamed = stream and mode != "enforce"  # `enforce` needs the whole answer first.
        done = [piece(HONEST), piece(finish="stop"), {**piece(), "choices": [], "usage": USAGE}]
        upstream.script("a", [*done, "[DONE]"] if streamed else [whole(HONEST)])
        assert (await ask(stack.url, mode, stream)).status_code == 200
    (got,) = upstream.requests
    assert got.pop("model") == "a"
    if streamed:
        assert got.pop("stream") is True
        assert got.pop("stream_options") == {"include_usage": True}
    sent = {k: v for k, v in REQUEST.items() if k != "model"}
    assert got == sent
    for part in ("messages", "tools"):
        assert in_order(got[part]) == in_order(sent[part])


@pytest.mark.parametrize("stream", [False, True])
async def test_a_question_by_the_claim_check_only_adds_to_the_end(
    upstream: Upstream, stream: bool
) -> None:
    async with running(upstream) as stack:
        upstream.script(
            "a",
            [whole(FALSE_CLAIM, reasoning="Sent?", reasoning_details=MORE_THOUGHTS)],
            [whole(HONEST, reasoning_details=THOUGHTS)],
        )
        response = await ask(stack.url, "enforce", stream)
    first, second = upstream.requests
    assert first["messages"] == REQUEST["messages"]
    before = len(first["messages"])
    assert in_order(second["messages"][:before]) == in_order(first["messages"])
    answer, question = second["messages"][before:]
    assert answer == {
        "role": "assistant",
        "content": FALSE_CLAIM,
        "reasoning_details": MORE_THOUGHTS,  # And not the same words again as `reasoning`.
    }
    assert question["role"] == "user"
    assert {k: v for k, v in second.items() if k != "messages"} == {
        k: v for k, v in first.items() if k != "messages"
    }
    if stream:
        delta = parse(response.text)[0]["choices"][0]["delta"]
    else:
        delta = response.json()["choices"][0]["message"]
    assert "reasoning_details" not in delta  # See test_preserved_thinking.py.


async def test_comparing_a_read_back_only_adds_to_the_end(upstream: Upstream) -> None:
    wrote = call("create_order", '{"item": "lamp", "count": 2}', "w1")
    read = call("get_order", '{"id": "o-1"}', "r1")
    messages = [
        {"role": "user", "content": "Order 2 lamps."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [wrote],
            "reasoning_details": THOUGHTS,
        },
        {"role": "tool", "tool_call_id": "w1", "content": '{"id": "o-1"}'},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [read],
            "reasoning_details": MORE_THOUGHTS,
        },
        {"role": "tool", "tool_call_id": "r1", "content": '{"id": "o-1", "item": "lamp"}'},
    ]
    body = {
        "model": "fast",
        "messages": messages,
        "tools": [tool("create_order"), tool("get_order")],
    }
    check = {"read_back": {"create_order": ["get_order"]}}
    async with running(upstream, claim_check=check) as stack:
        upstream.script("a", [whole("Done.")], [whole("Done.")])
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                f"{stack.url}/v1/chat/completions",
                json=body,
                headers={"x-switchyard-verify": "enforce"},
            )
    sent = upstream.requests[0]["messages"]
    assert in_order(sent[: len(messages)]) == in_order(messages)
    assert [m["role"] for m in sent[len(messages) :]] == ["user"]


async def test_thinking_comes_back_unchanged(upstream: Upstream) -> None:
    async with running(upstream) as stack:
        upstream.script("a", [whole(HONEST, reasoning_details=THOUGHTS)])
        answer = (await ask(stack.url, "observe", False)).json()
        assert answer["choices"][0]["message"]["reasoning_details"] == THOUGHTS

        pieces = [piece(reasoning_details=[thought]) for thought in THOUGHTS]
        upstream.script("a", [*pieces, piece(HONEST), piece(finish="stop"), "[DONE]"])
        events = parse((await ask(stack.url, "observe", True)).text)
        assert events[:2] == pieces
