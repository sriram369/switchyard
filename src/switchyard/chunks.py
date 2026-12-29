"""Turn a stream of chunks into one answer, and one answer into chunks."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

# Sent whole, and by some providers again in every chunk, so these are never glued together.
_WHOLE = frozenset(("id", "type", "name", "role", "format", "object", "finish_reason"))


def has_piece(chunk: dict[str, Any]) -> bool:
    """Whether a chunk holds part of the answer, or its end. After such a chunk has been passed on,
    no other model can take over."""
    for choice in chunk.get("choices") or []:
        delta = choice.get("delta") or {}
        if choice.get("finish_reason") or any(v for k, v in delta.items() if k != "role"):
            return True
    return False


def is_cut_off(body: dict[str, Any], sent: dict[str, Any]) -> bool:
    """Whether an answer stopped because it reached the `max_tokens` of the request that was sent.

    `finish_reason` should say "length" then, but not every provider does: one stopped in the middle
    of a list of tool calls and said "tool_calls". So the tokens are compared too."""
    if any(c.get("finish_reason") == "length" for c in body.get("choices") or []):
        return True
    limits = [_whole(sent.get(k)) for k in ("max_tokens", "max_completion_tokens")]
    limit = min(filter(None, limits), default=0) * max(1, _whole(sent.get("n")))
    return 0 < limit <= _whole((body.get("usage") or {}).get("completion_tokens"))


def _whole(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def is_only_usage(chunk: dict[str, Any]) -> bool:
    return not chunk.get("choices") and bool(chunk.get("usage"))


def sse(data: Any) -> str:
    text = data if isinstance(data, str) else json.dumps(data, separators=(",", ":"))
    return f"data: {text}\n\n"


class Assembler:
    """Puts an answer back together, as the non-streaming API would have sent it."""

    def __init__(self) -> None:
        self._top: dict[str, Any] = {}
        self._choices: dict[int, dict[str, Any]] = {}
        self._finished: set[int] = set()

    def add(self, chunk: dict[str, Any]) -> None:
        for key, value in chunk.items():
            if key not in ("choices", "object", "obfuscation") and value is not None:
                self._top[key] = value
        for position, choice in enumerate(chunk.get("choices") or []):
            index = choice.get("index")
            index = index if isinstance(index, int) else position
            whole = self._choices.setdefault(index, {})
            fields = {k: v for k, v in choice.items() if k not in ("index", "delta")}
            _merge(whole, {**fields, "message": choice.get("delta") or {}})
            if choice.get("finish_reason"):
                self._finished.add(index)

    @property
    def finished(self) -> bool:
        """The model said that it was done, so nothing is missing from the text."""
        return bool(self._choices) and self._finished == self._choices.keys()

    def about(self) -> dict[str, Any]:
        """The fields that identify the answer, for chunks that the gateway adds."""
        known: dict[str, Any] = {
            k: self._top[k] for k in ("id", "created", "model") if k in self._top
        }
        return {"object": "chat.completion.chunk", **known}

    def body(self) -> dict[str, Any]:
        choices = []
        for index, choice in sorted(self._choices.items()):
            whole = _joined(choice)
            message = {"role": "assistant", "content": None, **whole.pop("message", {})}
            for call in message.get("tool_calls") or []:
                if isinstance(call, dict):
                    call.pop("index", None)
            choices.append({"index": index, "message": message, "finish_reason": None, **whole})
        return {**self._top, "object": "chat.completion", "choices": choices}


class _Text(list[str]):
    """Pieces of a text. Joined once at the end, because adding to a long string gets slow."""


def _merge(whole: dict[str, Any], new: dict[str, Any]) -> None:
    for key, value in new.items():
        old = whole.get(key)
        if value is None:
            whole.setdefault(key, None)
        elif isinstance(value, dict):
            if not isinstance(old, dict):
                old = whole[key] = {}
            _merge(old, value)
        elif isinstance(value, list):
            if type(old) is not list:
                old = whole[key] = []
            _merge_list(old, value)
        elif isinstance(value, str) and key not in _WHOLE:
            if isinstance(old, _Text):
                old.append(value)
            else:
                whole[key] = _Text([value])
        elif value != "" or old is None:
            whole[key] = value


def _merge_list(whole: list[Any], new: list[Any]) -> None:
    for item in new:
        if not isinstance(item, dict):
            whole.append(item)
            continue
        target = _started(whole, item)
        if target is None:
            target = {}
            whole.append(target)
        _merge(target, item)


def _started(whole: list[Any], item: dict[str, Any]) -> dict[str, Any] | None:
    """The entry that `item` is the next piece of, if there is one."""
    if str(item.get("type")).startswith("reasoning."):
        # A model refuses its own thinking if two blocks were glued together or one was split.
        # Blocks come one after the other, so only the last one can go on.
        last = whole[-1] if whole and isinstance(whole[-1], dict) else None
        return last if last is not None and _same_block(last, item) else None
    if item.get("index") is None:
        return None
    same = (o for o in whole if isinstance(o, dict) and o.get("index") == item["index"])
    return next(same, None)


def _same_block(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """`index` is optional, and a summary and encrypted data can share one."""
    if any(old.get(k) != new.get(k) for k in ("type", "index")):
        return False
    if old.get("id") and new.get("id") and old["id"] != new["id"]:
        return False
    # Encrypted data comes whole. A signature is the end of a block of text.
    return new["type"] != "reasoning.encrypted" and not old.get("signature")


def _joined(value: Any) -> Any:
    if isinstance(value, _Text):
        return "".join(value)
    if isinstance(value, dict):
        return {k: _joined(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_joined(v) for v in value]
    return value


def as_chunks(body: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """A whole answer as a short stream: the content, the end, and the token counts."""
    top = {k: v for k, v in body.items() if k not in ("choices", "usage", "switchyard")}
    top["object"] = "chat.completion.chunk"
    ends = []
    for position, choice in enumerate(body["choices"]):
        index = choice.get("index", position)
        delta = {"role": "assistant", **(choice.get("message") or {})}
        calls = delta.get("tool_calls")
        if calls:
            delta["tool_calls"] = [{"index": n, **c} for n, c in enumerate(calls)]
        rest = {k: v for k, v in choice.items() if k not in ("index", "message", "finish_reason")}
        yield {
            **top,
            "choices": [{"index": index, "delta": delta, "finish_reason": None, **rest}],
        }
        reason = choice.get("finish_reason") or ("tool_calls" if calls else "stop")
        ends.append({"index": index, "delta": {}, "finish_reason": reason})
    note = {"switchyard": body["switchyard"]} if "switchyard" in body else {}
    yield {**top, "choices": ends, **note}
    if body.get("usage"):
        yield {**top, "choices": [], "usage": body["usage"]}
