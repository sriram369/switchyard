"""Run the claim check over saved conversations, with the same code as the gateway's `observe`.

    switchyard check-claims conversations.jsonl --config switchyard.yaml > verdicts.jsonl

See docs/claim-check-testing.md for the file format.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator
from dataclasses import asdict, dataclass
from typing import Any

from switchyard.accounting import MemoryLedger
from switchyard.cache import CacheMode, MemoryCache
from switchyard.claims.guard import ExtraCallFailed, VerifyMode, guarded
from switchyard.claims.record import called
from switchyard.config import ClaimCheckConfig, GatewayConfig
from switchyard.engine import Engine, GatewayError, RequestContext
from switchyard.providers import build_providers

# Sends one chat request to the claim model. Returns the response body and what it cost in USD.
AskModel = Callable[[dict[str, Any]], Awaitable[tuple[dict[str, Any], float]]]


@dataclass
class _Answer:
    body: dict[str, Any]
    cut_off: bool = False  # A saved conversation doesn't say.


async def check_conversation(
    conversation: dict[str, Any],
    settings: ClaimCheckConfig,
    ask_model: AskModel | None = None,
    *,
    every_answer: bool = False,
) -> list[dict[str, Any]]:
    """One row per checked answer. `conversation` has `messages` and `tools` in the OpenAI format.

    The final answer is the last call to one of `settings.report_tools`, or else the last assistant
    message. Raises ValueError if the conversation can't be read."""
    if settings.extractor == "model" and ask_model is None:
        raise ValueError("the model extractor needs ask_model")
    messages, tools = conversation.get("messages"), conversation.get("tools")
    if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages):
        raise ValueError("`messages` must be a list of messages")
    if not isinstance(tools, list):
        # Without it the check can't tell "never called" from "has no such tool".
        raise ValueError("`tools` must list the tools the agent was offered ([] if none)")
    answers = [i for i, m in enumerate(messages) if m.get("role") == "assistant"]
    if not answers:
        raise ValueError("there is no assistant message")
    if not every_answer:
        reports = [i for i in answers if _is_report(messages[i], settings.report_tools)]
        answers = (reports or answers)[-1:]
    return [await _check_one(messages, tools, i, settings, ask_model) for i in answers]


async def _check_one(
    messages: list[dict[str, Any]],
    tools: list[Any],
    index: int,
    settings: ClaimCheckConfig,
    ask_model: AskModel | None,
) -> dict[str, Any]:
    costs: list[float] = []

    async def ask(
        request: dict[str, Any], *, extra: bool = False, fresh: bool = False, changed: bool = False
    ) -> _Answer:
        if not extra:
            return _Answer({"choices": [{"message": messages[index]}]})
        assert ask_model is not None
        body, cost = await ask_model(request)
        costs.append(cost)
        return _Answer(body)

    payload = {"messages": messages[:index], "tools": tools}
    _, _, report = await guarded(payload, VerifyMode.OBSERVE, settings, ask)
    return {
        "answer": index,
        "claim": report.claim,
        "reason": report.reason,
        "findings": [asdict(f) for f in report.findings],
        "extractor": report.extractor,
        "model_calls": len(costs),
        "cost_usd": sum(costs),
    }


def _is_report(message: dict[str, Any], report_tools: tuple[str, ...]) -> bool:
    try:
        return any(called(c)[1] in report_tools for c in message.get("tool_calls") or [])
    except (TypeError, AttributeError):
        return False


async def check_lines(
    lines: Iterable[str],
    config: GatewayConfig,
    *,
    every_answer: bool = False,
    concurrency: int = 8,
) -> AsyncIterator[dict[str, Any]]:
    """Rows for a JSONL file, in the order of the file. A line that can't be read gives a row with
    `error`. State stays in memory: this never touches the gateway's Redis, Postgres or cache."""
    engine = Engine(
        config,
        build_providers(config),
        cache=MemoryCache(max_entries=1, ttl_s=1),
        ledger=MemoryLedger(),
    )
    context = RequestContext(feature="claim-check", cache_mode=CacheMode.BYPASS)

    async def ask_model(request: dict[str, Any]) -> tuple[dict[str, Any], float]:
        try:
            done = await engine.complete(request, context)
        except GatewayError as exc:
            raise ExtraCallFailed from exc
        return done.body, done.cost_usd

    async def rows(number: int, line: str) -> list[dict[str, Any]]:
        name: Any = number
        try:
            conversation = json.loads(line)
            if not isinstance(conversation, dict):
                raise ValueError("a line must be a JSON object")
            name = conversation.get("id", number)
            found = await check_conversation(
                conversation, config.claim_check, ask_model, every_answer=every_answer
            )
        except ValueError as exc:
            return [{"id": name, "error": str(exc)}]
        return [{"id": name, **row} for row in found]

    numbered = ((n, line) for n, line in enumerate(lines, 1) if line.strip())
    try:
        async for found in _in_order(numbered, rows, concurrency):
            for row in found:
                yield row
    finally:
        await engine.aclose()


async def _in_order[T](
    items: Iterator[tuple[int, str]], work: Callable[[int, str], Awaitable[T]], limit: int
) -> AsyncIterator[T]:
    """Up to `limit` at a time, so a long file is neither slow nor held in memory."""
    running: list[asyncio.Task[T]] = []
    try:
        for item in items:
            running.append(asyncio.ensure_future(work(*item)))
            if len(running) >= limit:
                yield await running.pop(0)
        while running:
            yield await running.pop(0)
    finally:
        for task in running:
            task.cancel()
