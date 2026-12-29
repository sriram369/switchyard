"""Decides which route serves a request.

A named model goes to that route. If the config has an `auto` section, model "auto" is scored for
difficulty with fixed rules. That experiment did not work out: of the 3 prompts that needed the
expensive model it found 1, and random picks do that in 1 of 5 tries (ADR 0013). It is off unless
the owner turns it on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from switchyard.config import GatewayConfig

_CODE = re.compile(r"```|\bdef \w+\(|\bclass \w+|\bfunction\b|\bSELECT\b.+\bFROM\b|=>|#include")
_REASONING = re.compile(
    r"\b(prove|proof|step[- ]by[- ]step|derive|analy[sz]e|debug|optimi[sz]e|trade-?offs?|"
    r"architect\w*|design|compare|refactor|why does|root cause)\b",
    re.IGNORECASE,
)
LONG_PROMPT_CHARS = 4000
LONG_CONVERSATION_TURNS = 12

# Signal weights. A request is "complex" when the summed weight reaches the configured threshold.
WEIGHTS = {
    "long_prompt": 0.4,
    "code": 0.3,
    "reasoning": 0.3,
    "tools": 0.3,
    "long_conversation": 0.2,
}


@dataclass(frozen=True)
class RouteDecision:
    route: str
    reason: str


class UnknownModelError(LookupError):
    pass


def score_difficulty(payload: dict[str, Any]) -> tuple[float, list[str]]:
    messages = payload.get("messages", [])
    text = "\n".join(_text(m.get("content")) for m in messages)
    signals: list[str] = []
    if len(text) >= LONG_PROMPT_CHARS:
        signals.append("long_prompt")
    if _CODE.search(text):
        signals.append("code")
    if _REASONING.search(text):
        signals.append("reasoning")
    if payload.get("tools"):
        signals.append("tools")
    if len(messages) >= LONG_CONVERSATION_TURNS:
        signals.append("long_conversation")
    return min(1.0, sum(WEIGHTS[s] for s in signals)), signals


def choose_route(config: GatewayConfig, payload: dict[str, Any]) -> RouteDecision:
    model = payload.get("model")
    if model != "auto":
        if model not in config.routes:
            raise UnknownModelError(
                f"unknown model {model!r}; available: {', '.join(available_models(config))}"
            )
        return RouteDecision(route=str(model), reason="requested")
    if config.auto is None:
        raise UnknownModelError('model "auto" is not enabled on this gateway')
    score, signals = score_difficulty(payload)
    complex_ = score >= config.auto.threshold
    route = config.auto.complex if complex_ else config.auto.simple
    detail = "+".join(signals) if signals else "no signals"
    return RouteDecision(route=route, reason=f"auto score={score:.2f} ({detail})")


def available_models(config: GatewayConfig) -> list[str]:
    names = sorted(config.routes)
    return (["auto"] if config.auto else []) + names


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return ""
