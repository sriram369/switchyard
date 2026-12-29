"""Prompt caching: the provider remembers the start of a prompt, and charges less for it if the next
request starts in the same way (ADR 0012). Not to be confused with our own cache of whole answers.

Most providers do this by themselves. Claude does it only if the request has a mark."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from switchyard.config import ProviderConfig, Target

# On the whole request, this covers everything up to the last message. It moves along as the
# conversation grows.
CLAUDE_MARK = {"type": "ephemeral"}
_MARKS = ("cache_control", "prompt_cache_breakpoint")
_USUAL_LIFETIMES = (None, "5m", "30m")


def marked(payload: dict[str, Any], provider: ProviderConfig, target: Target) -> dict[str, Any]:
    """The request with Claude's cache turned on, if that is likely to pay off.

    Writing to the cache costs a quarter more than ordinary input, so it needs a second request that
    reads it. Tools, or an answer in the history, mean that one is likely."""
    if not (provider.marks_claude and target.model.startswith("anthropic/")):
        return payload
    if not (payload.get("tools") or any(_is_answer(m) for m in payload["messages"])):
        return payload
    # The app's own marks may have other lifetimes, or use up the four that a request may have.
    # Either way, one more of ours can be an error.
    if any(True for _ in _marks(payload)):
        return payload
    return {**payload, "cache_control": dict(CLAUDE_MARK)}


def asks_for_long_cache(payload: dict[str, Any]) -> bool:
    """Whether the app asked for the longer lifetime, which costs more to write."""
    return any(
        isinstance(mark, dict) and mark.get("ttl") not in _USUAL_LIFETIMES
        for mark in _marks(payload)
    )


def _is_answer(message: dict[str, Any]) -> bool:
    return message.get("role") in ("assistant", "tool")


def _marks(payload: dict[str, Any]) -> Iterator[Any]:
    """Everything in a request that controls the prompt cache. It looks only where marks can be, so
    that a tool's own parameter with such a name isn't taken for one."""
    if "prompt_cache_options" in payload:
        yield payload["prompt_cache_options"]
    for part in _markable(payload):
        for name in _MARKS:
            if name in part:
                yield part[name]


def _markable(payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield payload
    for message in payload.get("messages") or []:
        yield message
        content = message.get("content")
        if isinstance(content, list):
            yield from (part for part in content if isinstance(part, dict))
    tools = payload.get("tools")
    for tool in tools if isinstance(tools, list) else []:
        if isinstance(tool, dict):
            yield tool
            if isinstance(tool.get("function"), dict):
                yield tool["function"]
