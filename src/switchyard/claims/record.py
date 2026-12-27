"""The tool record of one request: which tools the agent called, and what each result says.

The gateway sees every tool call and its result because the app sends them back to the model. This
module only reads that history. It runs nothing and trusts what the app sent (ADR 0008).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from typing import Any

from switchyard.claims.results import ResultState, may_have_worked, read_result
from switchyard.claims.words import leaves, parse_json, squash, text_of, word_set, words


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: Any
    result: Any
    state: ResultState
    reads: bool = False  # Looks something up instead of changing it.

    @property
    def may_have_worked(self) -> bool:
        return may_have_worked(self.state, self.result)

    @cached_property
    def arg_values(self) -> frozenset[str]:
        return _values(self.args)

    @cached_property
    def result_values(self) -> frozenset[str]:
        return _values(self.result)


def _values(value: Any) -> frozenset[str]:
    found = (squash(str(v)) for _, v in leaves(value) if not isinstance(v, bool))
    return frozenset(v for v in found if v)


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


_CHANGING = word_set(
    "update set change edit modify patch replace rename move enable disable cancel delete remove"
)


def is_safe_to_repeat(name: str) -> bool:
    """Doing it twice leaves things as they are, unlike sending, creating or paying twice."""
    first = next((w for w in words(name) if w in _WRITE_WORDS or w in _CHANGING), "")
    return first in _CHANGING


@lru_cache(maxsize=4096)
def _reads(name: str) -> bool:
    # The first telling word wins: `update_status` writes and `get_update_log` reads.
    for word in words(name):
        if word in _READ_WORDS:
            return True
        if word in _WRITE_WORDS:
            return False
    return False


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
            state = (
                read_result(name, args, result, reading=reading) if found else ResultState.MISSING
            )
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
