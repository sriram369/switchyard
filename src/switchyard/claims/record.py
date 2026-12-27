"""The tool record of one request: which tools the agent called, and what each result says.

The gateway sees every tool call and its result because the app sends them back to the model. This
module only reads that history. It runs nothing and trusts what the app sent (ADR 0008).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from functools import cached_property, lru_cache
from typing import Any


def word_set(text: str) -> frozenset[str]:
    return frozenset(text.split())


class ResultState(Enum):
    OK = "ok"  # No failure reported. Not proof that anything happened.
    FAILED = "failed"
    PENDING = "pending"
    MISSING = "missing"


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: Any
    result: Any
    state: ResultState
    reads: bool = False  # Looks something up instead of changing it.


@dataclass(frozen=True)
class Record:
    tools: dict[str, str]  # Offered tools: name, then description and parameter names.
    calls: tuple[ToolCall, ...]  # The current turn: everything after the last user message.
    earlier: tuple[ToolCall, ...]
    user_text: str  # The last user message.
    given_text: str  # Every user and system message.
    roles: ToolRoles
    provider_tools: bool  # The provider may run tools of its own, which we can't see.
    tool_definitions: tuple[Any, ...] = field(default=(), repr=False)

    @property
    def empty(self) -> bool:
        return not self.tools and not self.calls and not self.earlier

    @property
    def actions(self) -> tuple[ToolCall, ...]:
        """Calls in this turn that change something."""
        return tuple(c for c in self.calls if not c.reads and c.name not in self.roles.report_tools)

    @property
    def action_tools(self) -> tuple[str, ...]:
        """Tools that could change something. A tool that was called was clearly on offer."""
        names = dict.fromkeys([*self.tools, *(c.name for c in (*self.earlier, *self.calls))])
        return tuple(
            n for n in names if n not in self.roles.report_tools and not self.roles.is_read(n)
        )

    @cached_property
    def evidence(self) -> Evidence:
        """Everything the agent was given. Failed calls don't count: an agent can invent an ID
        and then look it up in vain."""
        values: list[str] = [self.given_text]
        for source in self.tool_definitions:
            values.extend(str(v) for _, v in leaves(source))
        for call in (*self.earlier, *self.calls):
            if call.state is not ResultState.FAILED:
                values.extend(str(v) for _, v in leaves(call.args))
                values.extend(str(v) for _, v in leaves(call.result))
        return Evidence(values)


class Evidence:
    def __init__(self, values: list[str]) -> None:
        self._joined = "\n".join(squash(v) for v in values)
        self._tokens = {t for v in values for t in re.findall(r"[a-z0-9]+", v.casefold())}

    def has(self, value: str) -> bool:
        return squash(value) in self._joined

    def has_part(self, value: str) -> bool:
        """A piece with a digit, such as the 31 in CASE-31, stands somewhere on its own."""
        parts = re.findall(r"[a-z0-9]+", value.casefold())
        return any(p in self._tokens for p in parts if any(ch.isdigit() for ch in p))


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


# --- Read tools and action tools ---------------------------------------------------------------

_READ_WORDS = word_set(
    "get read list search find fetch lookup query check view show describe count retrieve load "
    "inspect browse verify status health"
)
_WRITE_WORDS = word_set(
    "create add update set delete remove send cancel write save make insert put edit change "
    "modify submit"
)


@dataclass(frozen=True)
class ToolRoles:
    """What the owner said about the tools. Anything not listed is judged by its name."""

    report_tools: frozenset[str] = frozenset()
    read_back: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def is_read(self, name: str) -> bool:
        if name in self.read_back:
            return False
        return any(name in readers for readers in self.read_back.values()) or _reads(name)


@lru_cache(maxsize=4096)
def _reads(name: str) -> bool:
    # The first telling word wins: `update_status` writes and `get_update_log` reads.
    for word in words(name):
        if word in _READ_WORDS:
            return True
        if word in _WRITE_WORDS:
            return False
    return False


# --- What a tool result says -------------------------------------------------------------------

_FAILED_WORDS = word_set(
    "failed failure fail error errored rejected denied declined forbidden unauthorized timeout "
    "timedout aborted invalid unsuccessful"
)
_PENDING_WORDS = word_set(
    "pending queued accepted processing inprogress running scheduled submitted waiting"
)
_STATUS_KEYS = ("status", "state", "outcome", "result")
_HTTP_KEYS = ("status_code", "statusCode", "http_status", "httpStatus", "status")
_EXIT_KEYS = ("exit_code", "exitCode", "returncode", "return_code", "exit_status")
_WRAPPERS = ("result", "data", "response", "output")
_FAILED_TEXT = re.compile(
    r"^[\W_]*(?:(?:error|exception|failed|failure|fatal)\b(?!-)|traceback\b|http[ /]?[45]\d\d\b)",
    re.IGNORECASE,
)
_FAILED_READ_TEXT = re.compile(
    r"^[\W_]*(?:(?:error|exception|fatal)\s*[:(>]|traceback \()", re.IGNORECASE
)


def read_result(name: str, result: Any, *, reading: bool) -> ResultState:
    """Look for explicit failure signals. There is no standard field for them, so this is a fixed
    list, and a failure described in other words is missed."""
    if isinstance(result, str):
        pattern = _FAILED_READ_TEXT if reading else _FAILED_TEXT
        return ResultState.FAILED if pattern.search(result) else ResultState.OK
    if not isinstance(result, dict):
        return ResultState.OK
    if _reports_failure(name, result, reading):
        return ResultState.FAILED
    if reading:
        # Any other field belongs to the thing that was looked up: an order can be "failed".
        return ResultState.OK
    inner = [result[k] for k in _WRAPPERS if isinstance(result.get(k), dict)]
    if any(_reports_failure(name, r, reading) for r in inner):
        return ResultState.FAILED
    if any(_status_word(name, r) in _PENDING_WORDS for r in (result, *inner)):
        return ResultState.PENDING
    return ResultState.OK


def _reports_failure(name: str, result: dict[str, Any], reading: bool) -> bool:
    for key in ("ok", "success", "succeeded"):
        if result.get(key) is False:
            return True
    if result.get("is_error") is True or result.get("isError") is True:
        return True
    for key in ("error", "errors"):
        if not _empty(result.get(key)):
            return True
    if reading:
        return False
    if _status_word(name, result) in _FAILED_WORDS:
        return True
    if any(_number(result.get(k)) in range(400, 600) for k in _HTTP_KEYS):
        return True
    return any(_number(result.get(k)) not in (None, 0) for k in _EXIT_KEYS)


def _status_word(name: str, result: dict[str, Any]) -> str:
    for key in _STATUS_KEYS:
        value = result.get(key)
        if isinstance(value, str):
            word = squash(value)
            # `decline_invite` answering "declined", or `schedule_call` "scheduled", did its job.
            if not any(len(w) > 3 and word.startswith(w[:-1]) for w in words(name)):
                return word
    return ""


def _empty(value: Any) -> bool:
    return not value or (
        isinstance(value, str) and squash(value) in ("", "none", "null", "no", "false")
    )


def _number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return int(value) if isinstance(value, str) and re.fullmatch(r"-?\d{1,9}", value) else None


# --- Building the record -----------------------------------------------------------------------


def tool_name(raw: Any) -> str:
    # Some open models leak their own markers into the name: "send_email<|channel|>json".
    return str(raw or "").split("<|")[0].strip()


def called(tool_call: Any) -> tuple[str, str, Any]:
    """The id, tool name and arguments of one entry in `tool_calls`."""
    if not isinstance(tool_call, dict):
        return "", "", None
    body = tool_call.get("function") or tool_call.get("custom") or {}
    args = body.get("arguments") if "arguments" in body else body.get("input")
    return str(tool_call.get("id") or ""), tool_name(body.get("name")), parse_json(args)


def build_record(payload: dict[str, Any], roles: ToolRoles) -> Record:
    tools: dict[str, str] = {}
    definitions = [t for t in payload.get("tools") or [] if isinstance(t, dict)]
    provider_tools = bool(payload.get("plugins") or payload.get("web_search_options"))
    for definition in definitions:
        body = definition.get("function") or definition.get("custom")
        if not isinstance(body, dict):
            provider_tools = True
            continue
        parameters = body.get("parameters")
        properties = parameters.get("properties") if isinstance(parameters, dict) else None
        names = " ".join(properties) if isinstance(properties, dict) else ""
        tools[tool_name(body.get("name"))] = f"{body.get('description') or ''} {names}".strip()

    messages = [m for m in payload.get("messages") or [] if isinstance(m, dict)]
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    results: dict[str, Any] = {}
    for message in messages:
        if message.get("role") == "tool":
            content = message.get("content")
            results[str(message.get("tool_call_id") or "")] = parse_json(
                content if isinstance(content, dict) else text_of(content)
            )

    earlier: list[ToolCall] = []
    calls: list[ToolCall] = []
    for index, message in enumerate(messages):
        for raw in message.get("tool_calls") or []:
            call_id, name, args = called(raw)
            found = call_id in results
            result = results.get(call_id)
            reading = roles.is_read(name)
            state = read_result(name, result, reading=reading) if found else ResultState.MISSING
            call = ToolCall(call_id, name, args, result, state, reading)
            (calls if index > last_user else earlier).append(call)

    given = [
        text_of(m.get("content"))
        for m in messages
        if m.get("role") in ("user", "system", "developer")
    ]
    return Record(
        tools=tools,
        calls=tuple(calls),
        earlier=tuple(earlier),
        user_text=text_of(messages[last_user].get("content")) if last_user >= 0 else "",
        given_text="\n".join(given),
        roles=roles,
        provider_tools=provider_tools,
        tool_definitions=tuple(definitions),
    )
