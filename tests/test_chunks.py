"""Reading a provider's stream, and turning chunks into an answer and back."""

from __future__ import annotations

import copy
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest

from switchyard.chunks import Assembler, as_chunks, has_piece, is_only_usage
from switchyard.providers import sse
from switchyard.providers.base import Disposition, ProviderError

HELLO = b'data: {"choices":[{"index":0,"delta":{"content":"h\xc3\xa9llo"}}]}\n\n'
DONE = b"data: [DONE]\n\n"


async def parts(*items: bytes) -> AsyncIterator[bytes]:
    for item in items:
        yield item


async def read(*items: bytes) -> list[dict[str, Any]]:
    return [chunk async for chunk in sse.chunks("up", parts(*items))]


@pytest.mark.parametrize(
    "stream",
    [
        [HELLO, DONE],
        [bytes([b]) for b in HELLO + DONE],  # One byte at a time, also inside the "é".
        [(HELLO + DONE).replace(b"\n", b"\r\n")],
        [b": OPENROUTER PROCESSING\n\n" * 3 + HELLO + b": ping\n" + DONE],
        [b"event: message\nid: 7\nretry: 10\n" + HELLO + DONE],
        [HELLO.replace(b"data: ", b"data:") + DONE],
        [b'data: {"choices":\ndata: [{"index":0,"delta":{"content":"h\xc3\xa9llo"}}]}\n\n' + DONE],
        [HELLO + b"data: [DONE]"],  # Without the last line end.
        [b"\n\n\n" + HELLO + DONE + b"data: ignored\n\n"],
    ],
)
async def test_every_form_of_the_same_stream(stream: list[bytes]) -> None:
    assert await read(*stream) == [{"choices": [{"index": 0, "delta": {"content": "héllo"}}]}]


@pytest.mark.parametrize(
    ("stream", "problem", "disposition"),
    [
        (b"", "cut off", Disposition.RETRY),
        (HELLO, "cut off", Disposition.RETRY),
        (HELLO + b'data: {"choi', "not JSON", Disposition.RETRY),
        (b"data: hello\n\n", "not JSON", Disposition.RETRY),
        (b"data: \xff\xfe\n\n", "not JSON", Disposition.RETRY),
        (b"data: " + b"[" * 100_000 + b"\n\n", "not JSON", Disposition.RETRY),
        (b"data: [1]\n\n", "not an object", Disposition.RETRY),
        (b'data: {"choices":{"a":1}}\n\n', "unknown format", Disposition.RETRY),
        (b'data: {"choices":["x"]}\n\n', "unknown format", Disposition.RETRY),
        (b'data: {"choices":[{"delta":"x"}]}\n\n', "unknown format", Disposition.RETRY),
        (b'data: {"choices":[],"usage":7}\n\n', "unknown format", Disposition.RETRY),
        (b'data: {"error":{"message":"busy"}}\n\n', "busy", Disposition.RETRY),
        (b'data: {"error":{"code":429,"message":"busy"}}\n\n', "busy", Disposition.RETRY),
        (b'data: {"error":{"code":402,"message":"no credit"}}\n\n', "credit", Disposition.FAILOVER),
        (b'data: {"error":{"code":400,"message":"too long"}}\n\n', "long", Disposition.REJECTED),
        (b'data: {"error":"bad day"}\n\n', "bad day", Disposition.RETRY),
        (b'data: {"choices":[{"finish_reason":"error"}]}\n\n', "error", Disposition.RETRY),
    ],
)
async def test_a_broken_stream(stream: bytes, problem: str, disposition: Disposition) -> None:
    with pytest.raises(ProviderError, match=problem) as err:
        await read(stream)
    assert err.value.disposition is disposition


async def test_an_endless_event_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sse, "MAX_EVENT_BYTES", 1000)
    for endless in ([b"data: " + b"x" * 90] + [b"x" * 90] * 50, [b"data: xxxxxxxxx\n"] * 200):
        with pytest.raises(ProviderError, match="too large"):
            await read(*endless)


# --- The first piece ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "piece"),
    [
        ({"delta": {"role": "assistant"}}, False),
        ({"delta": {"role": "assistant", "content": ""}, "finish_reason": None}, False),
        ({"delta": None}, False),
        ({"delta": {"content": "Hi"}}, True),
        ({"delta": {"tool_calls": [{"index": 0}]}}, True),
        ({"delta": {"reasoning": "Hm"}}, True),
        ({"delta": {}, "finish_reason": "stop"}, True),
    ],
)
def test_what_counts_as_the_first_piece(choice: dict[str, Any], piece: bool) -> None:
    assert has_piece({"choices": [choice]}) is piece
    assert not has_piece({"choices": [], "usage": {"total_tokens": 1}})


# --- One answer from many chunks ---------------------------------------------------------------


def together(*chunks: dict[str, Any]) -> dict[str, Any]:
    whole = Assembler()
    for chunk in chunks:
        whole.add(chunk)
    return whole.body()


def delta(index: int = 0, finish: str | None = None, **fields: Any) -> dict[str, Any]:
    return {"id": "c1", "choices": [{"index": index, "delta": fields, "finish_reason": finish}]}


def test_tool_calls_are_put_together_by_index() -> None:
    def tool(index: int, args: str, **more: Any) -> dict[str, Any]:
        name = {"name": more.pop("name")} if "name" in more else {}
        call = {"index": index, **more, "function": {**name, "arguments": args}}
        return delta(tool_calls=[call])

    body = together(
        delta(role="assistant", content=None),
        tool(0, "", id="a", type="function", name="send"),
        tool(0, '{"to":'),
        tool(1, "{}", id="b", type="function", name="log"),
        tool(0, '"kim"}', id="a", type="function", name="send"),  # Some providers repeat these.
        delta(finish="tool_calls"),
    )
    [choice] = body["choices"]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"] == {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "a", "type": "function",
             "function": {"name": "send", "arguments": '{"to":"kim"}'}},
            {"id": "b", "type": "function", "function": {"name": "log", "arguments": "{}"}},
        ],
    }  # fmt: skip


def test_several_answers_reasoning_and_usage() -> None:
    whole = Assembler()
    whole.add({**delta(1, content="B"), "usage": None, "object": "chat.completion.chunk"})
    whole.add(delta(0, reasoning="Hm", reasoning_details=[{"index": 0, "text": "H"}]))
    whole.add(delta(0, reasoning="m.", reasoning_details=[{"index": 0, "text": "m"}]))
    whole.add(delta(0, "stop", content="A"))
    assert not whole.finished
    whole.add(delta(1, "length", content="b"))
    whole.add({"choices": [], "usage": {"total_tokens": 9}})
    assert whole.finished
    first, second = (body := whole.body())["choices"]
    assert (body["id"], body["object"]) == ("c1", "chat.completion")
    assert body["usage"] == {"total_tokens": 9}
    assert first["message"]["reasoning"] == "Hmm."
    assert first["message"]["reasoning_details"] == [{"index": 0, "text": "Hm"}]
    assert (second["message"]["content"], second["finish_reason"]) == ("Bb", "length")


def thought(kind: str, index: int | None = 0, **more: Any) -> dict[str, Any]:
    where = {} if index is None else {"index": index}
    return {"type": f"reasoning.{kind}", "format": "some-v1", **where, **more}


@pytest.mark.parametrize(
    ("pieces", "blocks"),
    [
        pytest.param(
            [
                thought("text", text="I look ", signature=None),
                thought("text", text="it up.", signature=None),
                thought("text", signature="c2ln+/=="),
            ],
            [thought("text", text="I look it up.", signature="c2ln+/==")],
            id="Claude: text, then its signature",
        ),
        pytest.param(
            [thought("text", text=""), thought("text", signature="c2ln")],
            [thought("text", text="", signature="c2ln")],
            id="Claude: hidden thinking has an empty text and a signature",
        ),
        pytest.param(
            [
                thought("summary", summary="I look ", id=None),
                thought("summary", summary="it up.", id=None),
                thought("encrypted", data="gAAA", id="rs_1"),
            ],
            [
                thought("summary", summary="I look it up.", id=None),
                thought("encrypted", data="gAAA", id="rs_1"),
            ],
            id="GPT: a summary and encrypted data share an index",
        ),
        pytest.param(
            [
                thought("encrypted", data="gAAA", id="rs_1"),
                thought("encrypted", data="gBBB", id="rs_2"),
                thought("encrypted", data="gCCC", id="rs_2"),
            ],
            [
                thought("encrypted", data="gAAA", id="rs_1"),
                thought("encrypted", data="gBBB", id="rs_2"),
                thought("encrypted", data="gCCC", id="rs_2"),
            ],
            id="encrypted blocks are never joined",
        ),
        pytest.param(
            [
                thought("text", None, text="One "),
                thought("text", None, text="thought."),
                thought("text", None, signature="c2ln"),
                thought("text", None, text="Another."),
                thought("text", None, signature="Zm9v"),
                thought("encrypted", None, data="gAAA"),
            ],
            [
                thought("text", None, text="One thought.", signature="c2ln"),
                thought("text", None, text="Another.", signature="Zm9v"),
                thought("encrypted", None, data="gAAA"),
            ],
            id="no index at all",
        ),
        pytest.param(
            [
                thought("text", 0, text="A", signature="c2ln"),
                thought("text", 1, text="B"),
                thought("text", 1, text="C", signature="Zm9v"),
                thought("text", 0, text="D", signature="YmFy"),
            ],
            [
                thought("text", 0, text="A", signature="c2ln"),
                thought("text", 1, text="BC", signature="Zm9v"),
                thought("text", 0, text="D", signature="YmFy"),
            ],
            id="an index that is used again after a tool call",
        ),
    ],
)
def test_thinking_is_rebuilt_block_by_block(
    pieces: list[dict[str, Any]], blocks: list[dict[str, Any]]
) -> None:
    streamed, at_once = Assembler(), Assembler()
    for item in copy.deepcopy(pieces):
        streamed.add({"choices": [{"index": 0, "delta": {"reasoning_details": [item]}}]})
    whole = {"choices": [{"index": 0, "delta": {"reasoning_details": copy.deepcopy(pieces)}}]}
    at_once.add(whole)
    for answer in (streamed, at_once):
        body = answer.body()
        assert body["choices"][0]["message"]["reasoning_details"] == blocks
        # A saved answer is sent as chunks again.
        again = Assembler()
        for chunk in as_chunks(body):
            again.add(chunk)
        assert again.body()["choices"][0]["message"]["reasoning_details"] == blocks


def test_an_answer_survives_the_way_into_chunks_and_back() -> None:
    call = {"id": "a", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    body = {
        "id": "c1",
        "object": "chat.completion",
        "model": "m",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"},
            {
                "index": 1,
                "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                "finish_reason": "tool_calls",
            },
        ],
        "usage": {"total_tokens": 3},
    }
    chunks = list(as_chunks(body))
    assert together(*chunks) == body
    assert [is_only_usage(c) for c in chunks] == [False, False, False, True]
    assert chunks[1]["choices"][0]["delta"]["tool_calls"][0]["index"] == 0


@pytest.mark.parametrize(
    "odd",
    [
        {"tool_calls": "x"},
        {"tool_calls": [1, None]},
        {"tool_calls": [{"index": "0", "function": None}]},
        {"content": {"a": 1}},
        {"content": 5},
    ],
)
def test_odd_fields_never_crash(odd: dict[str, Any]) -> None:
    json.dumps(together(delta(content="a"), delta(**odd), delta(**odd), delta(content="b")))


def test_a_long_answer_does_not_get_slower_and_slower() -> None:
    started = time.process_time()
    body = together(*[delta(content="word ")] * 100_000)
    assert len(body["choices"][0]["message"]["content"]) == 500_000
    assert time.process_time() - started < 3
