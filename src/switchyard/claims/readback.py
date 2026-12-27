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
from switchyard.claims.words import is_id_key, leaves, squash, word_set, words

_NOT_FOUND = re.compile(
    r"not[ _]?found|no such|does(?: not|n't) exist|unknown|\b404\b", re.IGNORECASE
)
# When the gateway stops asking the agent to look at its work. Each of these can only grow while the
# agent keeps going, so no agent can be kept busy forever by our questions.
MAX_REWRITES = 2  # Changes to an item that was already read back.
MAX_WRITES_AFTER_LOOK = 10  # Any writes after a first read-back, however different they look.
MAX_LOOKS = 2  # Reads that were meant for one write.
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


def may_compare(record: Record) -> bool:
    """Whether to ask the agent to compare: the newest thing in this turn is a read of something it
    wrote, and it hasn't already been over it several times."""
    last = len(record.calls) - 1
    if last < 0 or record.calls[last].state is not ResultState.OK:
        return False
    looks = _looks(record)
    seen = [sum(write in found for found in looks.values()) for write in looks.get(last, ())]
    return bool(seen) and min(seen) <= MAX_LOOKS and _may_ask(record, looks)


def may_ask_to_look(record: Record, calls: set[str]) -> bool:
    """Whether to ask the agent to read back these writes. Not if it already tried and it settled
    nothing: a second question would get the same answer."""
    looks = _looks(record)
    for index, call in enumerate(record.calls):
        if call.id in calls and _is_write(call):
            readers = record.roles.read_back.get(call.name, ())
            tries = sum(
                read > index
                and record.calls[read].name in readers
                and (index in found or not found)
                for read, found in looks.items()
            )
            if tries < MAX_LOOKS:
                return _may_ask(record, looks)
    return False


def _may_ask(record: Record, looks: dict[int, set[int]]) -> bool:
    first_look = min((read for read, found in looks.items() if found), default=len(record.calls))
    later_writes = sum(_is_write(c) for c in record.calls[first_look:])
    return _rewrites(record, looks) < MAX_REWRITES and later_writes < MAX_WRITES_AFTER_LOOK


def rewrites(record: Record) -> int:
    """How often the agent changed or repeated something that it had already written and read back.
    Reading an input first, or writing several different items, doesn't count."""
    return _rewrites(record, _looks(record))


def _rewrites(record: Record, looks: dict[int, set[int]]) -> int:
    count = 0
    read_back: set[int] = set()
    for index, call in enumerate(record.calls):
        if _is_write(call):
            count += any(
                _changes_again(record.calls[w], call) or _looks_like_a_copy(record.calls[w], call)
                for w in read_back
            )
        read_back |= looks.get(index, set())
    return count


def _looks(record: Record) -> dict[int, set[int]]:
    """For each call to a read-back tool, by position: which earlier writes it read back."""
    readers = record.roles.read_back
    all_readers = {name for names in readers.values() for name in names}
    return {
        i: {
            w
            for w, write in enumerate(record.calls[:i])
            if _is_write(write)
            and read.name in readers.get(write.name, ())
            and same_item(write, read)
        }
        for i, read in enumerate(record.calls)
        if read.name in all_readers
    }


def _is_write(call: ToolCall) -> bool:
    return not call.reads and call.state in _DONE


def _ids(value: Any) -> set[str]:
    return {squash(str(v)) for k, v in leaves(value) if is_id_key(k)} - {""}


_PLACES = word_set("path file filename filepath targetpath destinationpath outputpath")
_NAMES = word_set("title name subject to recipient recipients")


def _places(value: Any) -> set[str]:
    """Files are often known only by their path."""
    found = (str(v).strip().casefold() for k, v in leaves(value) if squash(k) in _PLACES)
    return {p.removeprefix("./").lstrip("/") for p in found} - {""}


def _names(args: Any) -> set[tuple[str, str]]:
    found = (
        (k, squash(str(v))) for k, v in leaves(args) if words(k)[-1:] and words(k)[-1] in _NAMES
    )
    return {(k, name) for k, name in found if name}


def _changes_again(write: ToolCall, later: ToolCall) -> bool:
    """A later successful change of the same item replaces this write."""
    if not _is_write(later):
        return False
    item = _ids(write.result) or _ids(write.args)
    if item & _ids(later.args):
        return True
    return bool((_places(write.args) | _places(write.result)) & _places(later.args))


def _looks_like_a_copy(write: ToolCall, later: ToolCall) -> bool:
    """The same tool made something with the same title or recipient, for example an event at a
    corrected time next to the wrong one. Both exist, so this doesn't replace the first."""
    if write.name != later.name:
        return False
    names = _names(write.args)
    return write.args == later.args or (bool(names) and names == _names(later.args))


def same_item(write: ToolCall, read: ToolCall) -> bool:
    created = _ids(write.result)
    if read.arg_values & (write.arg_values | created):
        return True
    # A tool that returns no ID leaves only the title to find the item by, for example in a list.
    known = created or {name for _, name in _names(write.args)}
    return bool(known & read.result_values)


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
