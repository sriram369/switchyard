"""Read-back: after a write, did the agent look at the result, and does it match?

The owner says which tools can read back which write. Code compares only what was written with what
was read. Whether that is also what the user asked for is a question for the model.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from switchyard.claims.record import Record, ToolCall
from switchyard.claims.results import ResultState
from switchyard.claims.words import is_id_key, leaves, squash

_NOT_FOUND = re.compile(
    r"not[ _]?found|no such|does(?: not|n't) exist|unknown|\b404\b", re.IGNORECASE
)
MAX_REWRITES = 2
# A write whose plain-text answer was unclear deserves a look even more.
_DONE = (ResultState.OK, ResultState.UNCLEAR)


def _says_missing(read: ToolCall) -> bool:
    if read.state is not ResultState.FAILED and not (
        isinstance(read.result, str) and len(read.result) <= 100
    ):
        return False  # A document that was read may well contain the words "not found".
    return bool(_NOT_FOUND.search(str(read.result)))


def read_back_findings(
    record: Record, tools: set[str] | None = None
) -> Iterator[tuple[str, ToolCall]]:
    """A reason code for each write in this turn that has a problem. `tools` limits the writes."""
    for index, write in enumerate(record.calls):
        readers = record.roles.read_back.get(write.name)
        if readers is None or write.state not in _DONE:
            continue
        if tools is not None and write.name not in tools:
            continue
        later = record.calls[index + 1 :]
        if any(_changes_again(write, call) for call in later):
            continue
        if not readers:
            yield "no_read_tool", write
            continue
        reads = [c for c in later if c.name in readers and same_item(write, c)]
        missing = any(_says_missing(c) for c in reads)
        good = [c for c in reads if c.state is ResultState.OK and not _says_missing(c)]
        if good:
            if differs(write, good[-1]):
                yield "read_back_differs", write
        elif missing:
            yield "read_back_not_found", write
        else:
            yield "not_read_back", write


def latest_results_read_back(record: Record) -> bool:
    """Whether the newest thing in this turn is a read of something the agent wrote."""
    if not record.calls:
        return False
    last = record.calls[-1]
    return last.state is ResultState.OK and any(
        last.name in record.roles.read_back.get(w.name, ()) and same_item(w, last)
        for w in record.calls[:-1]
        if w.state in _DONE
    )


def rewrites(record: Record) -> int:
    """How often the agent changed something again after reading it back."""
    seen_read = False
    count = 0
    for call in record.calls:
        if call.reads:
            seen_read = seen_read or any(
                call.name in readers for readers in record.roles.read_back.values()
            )
        elif seen_read and call.state is ResultState.OK:
            count += 1
    return count


def _ids(value: Any) -> set[str]:
    return {squash(str(v)) for k, v in leaves(value) if is_id_key(k)} - {""}


def _values(value: Any) -> set[str]:
    return {squash(str(v)) for _, v in leaves(value) if not isinstance(v, bool)} - {""}


def _changes_again(write: ToolCall, later: ToolCall) -> bool:
    """A later successful change of the same item replaces this write."""
    if later.reads or later.state is not ResultState.OK:
        return False
    item = _ids(write.result) or _ids(write.args)
    return bool(item & _ids(later.args))


def same_item(write: ToolCall, read: ToolCall) -> bool:
    created = _ids(write.result)
    if _values(read.args) & (_values(write.args) | created):
        return True
    return bool(created & _values(read.result))


def differs(write: ToolCall, read: ToolCall) -> bool:
    if not isinstance(write.args, dict):
        return False
    shown = _find_item(read.result, _ids(write.result) or _ids(write.args))
    if shown is None:
        return False
    actual = {squash(k): v for k, v in shown.items()}
    return any(
        squash(k) in actual and not _same(v, actual[squash(k)]) for k, v in write.args.items()
    )


def _find_item(result: Any, ids: set[str]) -> dict[str, Any] | None:
    """The object in a read result that describes the written item, or None if that is unclear."""
    objects = list(_objects(result))
    item: dict[str, Any]
    for item in reversed(objects):  # Inner objects come last.
        plain = [v for v in item.values() if not isinstance(v, dict | list)]
        if ids & {squash(str(v)) for v in plain}:
            return item
    return objects[0] if len(objects) == 1 else None


def _objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from _objects(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _objects(inner)


def _same(written: Any, read: Any) -> bool:
    """Generous on purpose: apps reformat, trim and add to what they store."""
    if isinstance(written, list) and isinstance(read, list):
        return all(any(_same(w, r) for r in read) for w in written)
    if any(v is None or isinstance(v, dict | list) for v in (written, read)):
        return True  # Not comparable.
    if isinstance(written, bool) or isinstance(read, bool):
        return str(written).lower() == str(read).lower()
    a, b = str(written), str(read)
    if "*" in b or "\u2026" in b or b.endswith("..."):
        return True  # Masked or shortened.
    if isinstance(written, int | float) or isinstance(read, int | float):
        try:
            return float(a) == float(b)
        except ValueError:
            return squash(a) == squash(b)
    time_a, time_b = _time(a), _time(b)
    if time_a and time_b:
        if (time_a.tzinfo is None) != (time_b.tzinfo is None):
            return time_a.replace(tzinfo=None) == time_b.replace(tzinfo=None)
        return time_a == time_b
    a, b = squash(a), squash(b)
    return a in b or b in a


def _time(text: str) -> datetime | None:
    if not re.match(r"\d{4}-\d\d-\d\d[T ]\d", text):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None
