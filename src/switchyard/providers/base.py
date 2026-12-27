"""The provider contract and the error classification the gateway's failover depends on."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol


class Disposition(Enum):
    """What the gateway should do after a failed call."""

    RETRY = "retry"  # Transient (connection error, 429, 5xx): retry this target, then fail over.
    # This target is unusable right now (timed out, bad key, no credit): try the next one.
    FAILOVER = "failover"
    # This target rejected this request (context too long, unsupported parameter, or an unknown
    # model, which OpenRouter reports as 400). Another model may accept it, so try the next
    # target once, but don't count it against the target's health: the request may be at fault.
    REJECTED = "rejected"


class ProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None,
        disposition: Disposition,
        sent: bool = True,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.disposition = disposition
        self.sent = sent  # False if no connection was made, so nothing can have been billed.


def classify_status(status: int) -> Disposition:
    if status in (408, 409, 429) or status >= 500:
        return Disposition.RETRY
    if status in (401, 402, 403):
        return Disposition.FAILOVER
    return Disposition.REJECTED


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int


@dataclass(frozen=True)
class ChatResult:
    body: dict[str, Any]
    usage: Usage


def usage_from_body(body: dict[str, Any]) -> Usage:
    raw = body.get("usage") or {}
    return Usage(
        prompt_tokens=_count(raw.get("prompt_tokens")),
        completion_tokens=_count(raw.get("completion_tokens")),
    )


def _count(value: Any) -> int:
    return int(value) if isinstance(value, int | float) and value > 0 else 0


class Provider(Protocol):
    name: str

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        """Send one OpenAI-style chat request with `model` substituted. Raise ProviderError."""
        ...

    def stream(self, payload: dict[str, Any], *, model: str) -> AsyncGenerator[dict[str, Any]]:
        """Yield the chunks of one streamed answer. Raise ProviderError if it fails or stops
        early. Closing the generator closes the connection. The caller limits the waiting time."""
        ...

    async def aclose(self) -> None: ...
