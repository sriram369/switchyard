"""Read a server-sent event stream: the format providers use to send an answer piece by piece."""

from __future__ import annotations

import json
from collections.abc import AsyncIterable, AsyncIterator
from typing import Any

from switchyard.providers.base import Disposition, ProviderError, classify_status

MAX_EVENT_BYTES = 16 * 1024 * 1024  # Large enough for an image in one chunk.


class TooLarge(Exception):
    pass


async def _lines(parts: AsyncIterable[bytes]) -> AsyncIterator[bytes]:
    pending: list[bytes] = []
    size = 0
    async for part in parts:
        *complete, rest = part.split(b"\n")
        for line in complete:
            yield b"".join([*pending, line]).removesuffix(b"\r")
            pending, size = [], 0
        if rest:
            pending.append(rest)
            size += len(rest)
            if size > MAX_EVENT_BYTES:
                raise TooLarge
    if pending:
        yield b"".join(pending).removesuffix(b"\r")


async def events(parts: AsyncIterable[bytes]) -> AsyncIterator[bytes]:
    """The `data` of each event. Comments and other fields are left out."""
    data: list[bytes] = []
    size = 0
    async for line in _lines(parts):
        if not line:
            if data:
                yield b"\n".join(data)
            data, size = [], 0
        elif line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
            size += len(line)
            if size > MAX_EVENT_BYTES:
                raise TooLarge
    if data:  # The last blank line is sometimes missing.
        yield b"\n".join(data)


async def chunks(name: str, parts: AsyncIterable[bytes]) -> AsyncIterator[dict[str, Any]]:
    """The chunks of one answer. Raises ProviderError if the stream reports an error, can't be read
    or stops before `[DONE]`."""
    try:
        async for data in events(parts):
            if data.strip() == b"[DONE]":
                return
            yield _chunk(name, data)
    except TooLarge:
        raise _broken(name, "sent an event that is too large") from None
    raise _broken(name, "stream was cut off")


def _chunk(name: str, data: bytes) -> dict[str, Any]:
    try:
        chunk = json.loads(data)
    except (ValueError, RecursionError):
        raise _broken(name, "sent a chunk that is not JSON") from None
    if not isinstance(chunk, dict):
        raise _broken(name, "sent a chunk that is not an object")
    error = chunk.get("error")
    choices = chunk.get("choices") or []
    readable = isinstance(choices, list) and all(_is_choice(c) for c in choices)
    if not error and readable and isinstance(chunk.get("usage") or {}, dict):
        if not any(c.get("finish_reason") == "error" for c in choices):
            return chunk
        error = "the model reported an error"
    if not error:
        raise _broken(name, "sent a chunk with an unknown format")
    code = error.get("code") if isinstance(error, dict) else None
    status = code if isinstance(code, int) and 400 <= code < 600 else None
    message = error.get("message", "") if isinstance(error, dict) else error
    raise ProviderError(
        f"{name}: error in the stream: {str(message)[:200]}",
        status=status,
        disposition=classify_status(status) if status else Disposition.RETRY,
    )


def _is_choice(choice: Any) -> bool:
    return isinstance(choice, dict) and isinstance(choice.get("delta") or {}, dict)


def _broken(name: str, what: str) -> ProviderError:
    return ProviderError(f"{name}: {what}", status=None, disposition=Disposition.RETRY)
