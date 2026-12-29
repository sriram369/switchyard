"""Small text and JSON helpers for the claim check."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from functools import lru_cache
from typing import Any


def word_set(text: str) -> frozenset[str]:
    return frozenset(text.split())


def squash(text: str) -> str:
    """Letters and digits only, so "ORD 12-4" and "ord-124" compare equal."""
    return re.sub(r"[\W_]+", "", text.casefold())


def leaves(value: Any, key: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from leaves(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from leaves(v, key)
    elif value is not None:
        yield key, value


def words(name: str) -> list[str]:
    """Split a tool or field name: `createCalendarEvent` and `create-calendar_event` alike."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.findall(r"[a-z]+|\d+", spaced.casefold())


def text_of(content: Any) -> str:
    """Message content is a string or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = (p.get("text") for p in content if isinstance(p, dict))
        return "\n".join(p for p in parts if isinstance(p, str))
    return ""


def parse_json(text: Any) -> Any:
    """JSON if it is JSON, otherwise the value as it came."""
    if not isinstance(text, str):
        return text
    stripped = text.strip()
    if stripped[:1] not in ("{", "["):
        return text
    try:
        return json.loads(stripped)
    except (ValueError, RecursionError):
        return text


_ID_WORDS = word_set("id ids uuid guid")
_NUMBER_WORDS = word_set("number no code reference ref")
_NUMBERED = word_set(
    "order ticket invoice booking reservation confirmation tracking reference case transaction "
    "receipt refund shipment"
)
# IDs an agent may make up itself.
_OWN_IDS = word_set("report trace correlation idempotency request run session")


@lru_cache(maxsize=4096)
def is_id_key(key: str) -> bool:
    """Whether a field name says that it holds an ID: `event_id`, `orderId`, `tracking_number`."""
    parts = words(key)
    if not parts or not _OWN_IDS.isdisjoint(parts):
        return False
    if parts[-1] in _ID_WORDS or parts == ["reference"]:
        return True
    return parts[-1] in _NUMBER_WORDS and not _NUMBERED.isdisjoint(parts[:-1])
