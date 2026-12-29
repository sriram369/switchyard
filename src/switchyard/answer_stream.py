"""One streamed answer, from its first piece to the bill (ADR 0009)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

from switchyard.chunks import Assembler, has_piece, is_only_usage, sse
from switchyard.claims.guard import ClaimReport
from switchyard.providers.base import Disposition, ProviderError, Usage

log = logging.getLogger("switchyard.stream")

# How the answer ended. "interrupted": the model broke off. "client_left": the client hung up.
Ending = Literal["complete", "interrupted", "client_left"]


@dataclass(frozen=True)
class OpenStream:
    """A provider's stream that has produced its first piece."""

    held: list[dict[str, Any]]  # Everything received so far.
    rest: AsyncGenerator[dict[str, Any]]


async def read_first_piece(source: AsyncGenerator[dict[str, Any]]) -> OpenStream:
    held: list[dict[str, Any]] = []
    async for chunk in source:
        held.append(chunk)
        if has_piece(chunk):
            return OpenStream(held, source)
    raise ProviderError(
        "the stream ended without an answer", status=None, disposition=Disposition.RETRY
    )


@dataclass(frozen=True)
class Bill:
    cost_usd: float
    cost_source: str
    usage: Usage


class AnswerStream:
    """What the client reads. `events` may stop at any point; `close` must always follow, and is
    where the answer is charged, saved and logged."""

    def __init__(
        self,
        opened: OpenStream,
        *,
        wants_usage: bool,
        pause_s: float,
        max_s: float,
        clock: Callable[[], float],
        price: Callable[[dict[str, Any]], Bill],
        settle: Callable[[Ending, dict[str, Any], Bill], Awaitable[None]],
        is_cut_off: Callable[[dict[str, Any]], bool],
        judge: Callable[[dict[str, Any], Bill], Awaitable[tuple[ClaimReport, Bill]]] | None,
    ) -> None:
        self._opened = opened
        self._wants_usage = wants_usage
        self._pause_s = pause_s
        self._max_s = max_s
        self._clock = clock
        self._price = price
        self._settle = settle
        self._is_cut_off = is_cut_off
        self._judge = judge
        self._answer = Assembler()
        self._events = self._run()
        self.ending: Ending = "client_left"
        self.claim: ClaimReport | None = None
        self.bill: Bill | None = None
        self.cut_off = False

    def __aiter__(self) -> AsyncGenerator[str]:
        return self._events

    async def _run(self) -> AsyncGenerator[str]:
        try:
            async for chunk in self._chunks():
                self._answer.add(chunk)
                if self._wants_usage or not is_only_usage(chunk):
                    yield sse(chunk)
        except ProviderError as exc:
            if not self._answer.finished:
                self.ending = "interrupted"
                # Without the message, which could quote the conversation.
                log.warning("stream interrupted (status %s, %s)", exc.status, exc.disposition.value)
                yield sse(self._interrupted())
                return
        self.ending = "complete"
        if self._judge is not None:
            body = self._answer.body()
            self.claim, self.bill = await self._judge(body, self._price(body))
            yield sse(self._verdict(self.claim, self.bill))
        yield sse("[DONE]")

    async def _chunks(self) -> AsyncGenerator[dict[str, Any]]:
        ends_at = self._clock() + self._max_s
        for chunk in self._opened.held:
            yield chunk
        while True:
            left = ends_at - self._clock()
            try:
                async with asyncio.timeout(max(0.0, min(self._pause_s, left))):
                    chunk = await anext(self._opened.rest)
            except StopAsyncIteration:
                return
            except TimeoutError:
                too_long = left < self._pause_s
                raise ProviderError(
                    "the stream took too long" if too_long else "the stream went silent",
                    status=None,
                    disposition=Disposition.FAILOVER,
                ) from None
            yield chunk

    def _interrupted(self) -> dict[str, Any]:
        # The form OpenRouter uses. The OpenAI libraries raise an exception when they see `error`.
        return {
            **self._answer.about(),
            "error": {
                "message": "The model stopped in the middle of its answer.",
                "type": "switchyard",
                "code": "stream_interrupted",
            },
            "choices": [{"index": 0, "delta": {}, "finish_reason": "error"}],
        }

    def _verdict(self, claim: ClaimReport, bill: Bill) -> dict[str, Any]:
        # With one empty choice, because some clients crash on a chunk that has none.
        return {
            **self._answer.about(),
            "choices": [{"index": 0, "delta": {}, "finish_reason": None}],
            "switchyard": {**claim.fields(), "cost_usd": bill.cost_usd},
        }

    async def close(self) -> None:
        await self._events.aclose()
        await self._opened.rest.aclose()
        body = self._answer.body()
        self.cut_off = self._is_cut_off(body)
        own = self._price(body)
        self.bill = self.bill or own
        await self._settle(self.ending, body, own)
