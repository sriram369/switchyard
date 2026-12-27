"""Run the claim check around one chat request (ADR 0008).

`observe` only labels the answer. `enforce` may also ask the model once more, hold back a report
that was sent too early, and mark an answer it could not confirm. It never runs a tool, never
withholds an answer, and never turns a good answer into an error.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Protocol

from switchyard.claims.decide import (
    NONE,
    UNSUPPORTED,
    Finding,
    Verdict,
    as_json,
    check,
    just,
)
from switchyard.claims.extract import Extraction, Extractor, ExtractorError, RulesExtractor
from switchyard.claims.model_extractor import ModelExtractor
from switchyard.claims.readback import may_ask_to_look, may_compare
from switchyard.claims.record import Record, ToolRoles, build_record, called, is_safe_to_repeat
from switchyard.claims.words import parse_json
from switchyard.config import ClaimCheckConfig

log = logging.getLogger("switchyard.claims")

NOTICE = "[Not confirmed: this action could not be verified.]"


class VerifyMode(Enum):
    OFF = "off"
    OBSERVE = "observe"
    ENFORCE = "enforce"

    @classmethod
    def parse(cls, raw: str | None) -> VerifyMode:
        if raw is None or raw == "":
            return cls.OFF
        try:
            return cls(raw.lower())
        except ValueError:
            raise ValueError(f"verify mode must be off, observe or enforce, got {raw!r}") from None


@dataclass(frozen=True)
class ClaimReport:
    """What the caller learns, in the x-switchyard-claim headers."""

    claim: str
    reason: str
    findings: tuple[Finding, ...]
    first: str | None = None  # `enforce` only: the verdict before any retry.
    retries: int | None = None  # `enforce` only.
    # Who listed the claims. "rules" with the "model" setting means that the model failed.
    extractor: str | None = None
    # `enforce` only: the answer has no thinking, because it was written in another conversation
    # than the one the app knows.
    thinking_removed: bool = False

    def fields(self) -> dict[str, Any]:
        """The verdict as JSON, for the last chunk of a stream."""
        detail = [
            {k: v for k, v in (("tool", f.tool), ("call", f.call), ("reason", f.reason)) if v}
            for f in self.findings[:10]
        ]
        found = {
            "claim": self.claim,
            "reason": self.reason,
            "detail": detail,
            "extractor": self.extractor,
            "first": self.first,
            "retries": self.retries,
            "thinking": "removed" if self.thinking_removed else None,
        }
        return {k: v for k, v in found.items() if v is not None}

    def headers(self) -> dict[str, str]:
        found = {
            "x-switchyard-claim": self.claim,
            "x-switchyard-claim-reason": self.reason,
            "x-switchyard-claim-detail": json.dumps(self.fields()["detail"], separators=(",", ":")),
        }
        if self.extractor is not None:
            found["x-switchyard-claim-extractor"] = self.extractor
        if self.first is not None:
            found["x-switchyard-claim-first"] = self.first
            found["x-switchyard-claim-retries"] = str(self.retries)
        if self.thinking_removed:
            found["x-switchyard-claim-thinking"] = "removed"
        return found


class ExtraCallFailed(Exception):
    """A model call that the check asked for did not work. The original answer still stands."""


class RequestRefused(Exception):
    """A model refused a request that has a message from us, and may accept the app's own."""


class _HasBody(Protocol):
    @property
    def body(self) -> dict[str, Any]: ...

    @property
    def cut_off(self) -> bool: ...


class Ask[C: _HasBody](Protocol):
    """Send one chat request. A failure is a gateway error for the app, with two exceptions:
    `extra` calls raise ExtraCallFailed, and `changed` ones raise RequestRefused if a model refused
    the request itself."""

    def __call__(
        self,
        payload: dict[str, Any],
        /,
        *,
        extra: bool = False,
        fresh: bool = False,
        changed: bool = False,
    ) -> Awaitable[C]: ...


async def guarded[C: _HasBody](
    payload: dict[str, Any], mode: VerifyMode, settings: ClaimCheckConfig, ask: Ask[C]
) -> tuple[C, dict[str, Any], ClaimReport]:
    """The delivered completion, the body to send (it may carry a notice), and the verdict."""
    enforcing = mode is VerifyMode.ENFORCE
    record = _record(payload, settings)
    if enforcing and record is not None and _should_compare(record):
        first, request = await _compared(payload, record, ask)
    else:
        first, request = await ask(payload), payload  # An outage is an ordinary gateway error.
    hidden = request is not payload  # The app will never see what we added.
    try:
        return await _judged(first, request, hidden, record, enforcing, settings, ask)
    except Exception as exc:
        # Only the type: the message could quote the conversation.
        log.warning("claim check failed: %s", type(exc).__name__)
        failed = just("check_failed")
        report = ClaimReport(failed.claim, failed.reason, failed.findings)
        if enforcing:
            report = replace(report, first=failed.claim, retries=0)
        return first, *_delivered(first.body, first.body, report, hidden)


async def _compared[C: _HasBody](
    payload: dict[str, Any], record: Record, ask: Ask[C]
) -> tuple[C, dict[str, Any]]:
    """The first answer after the agent read its work back, and the request that led to it.

    We add a message that the app doesn't know about. It must never leave the app worse off than
    without it, so if it leads to nothing useful, the app's own request is sent."""
    request = _plus(payload, [{"role": "user", "content": COMPARE}])
    try:
        answer = await ask(request, changed=True)
    except RequestRefused:
        return await ask(payload), payload
    if _repeats(answer.body, record):
        # Our message must not be the reason for a second email or payment.
        return await ask(payload), payload
    if _blank(answer.body) or answer.cut_off:
        try:
            return await ask(payload, extra=True), payload
        except ExtraCallFailed:
            pass  # Half an answer is better than an error.
    return answer, request


async def _judged[C: _HasBody](
    done: C,
    request: dict[str, Any],
    hidden: bool,
    record: Record | None,
    enforcing: bool,
    settings: ClaimCheckConfig,
    ask: Ask[C],
) -> tuple[C, dict[str, Any], ClaimReport]:
    if record is None:
        raise ValueError("unreadable request")

    async def ask_claim_model(question: dict[str, Any]) -> dict[str, Any]:
        return (await ask(question, extra=True)).body

    extractor = _extractor(settings, ask_claim_model)
    verdict = await check(done.body, record, extractor, cut_off=done.cut_off)
    if not enforcing:
        report = ClaimReport(verdict.claim, verdict.reason, verdict.findings)
        return done, done.body, replace(report, extractor=extractor.name)

    first = verdict.claim
    retries = 0
    asked_to_read = False
    while retries < settings.max_retries and verdict.reason != "report_before_results":
        unread = {f.call for f in verdict.findings if f.reason == "not_read_back"}
        asks_to_read = not asked_to_read and may_ask_to_look(record, unread)
        if verdict.claim != UNSUPPORTED and not asks_to_read:
            break
        request = _plus(request, _feedback(done.body, verdict, record, settings, asks_to_read))
        asked_to_read = asked_to_read or asks_to_read
        retries += 1
        try:
            again = await ask(request, extra=True, fresh=True)
        except ExtraCallFailed:
            break
        if _blank(again.body) or again.cut_off:
            break  # Half a rewrite is worse than the whole first answer.
        repeated = _repeated_action(again.body, record)
        if repeated is not None:
            # A second email or payment is worse than an answer marked "not confirmed".
            verdict = Verdict((*verdict.findings, Finding("repeat_stopped", repeated)))
            break
        done, hidden, verdict = again, True, await check(again.body, record, extractor)

    body = done.body
    report = ClaimReport(
        verdict.claim, verdict.reason, verdict.findings, first, retries, extractor.name
    )
    if verdict.reason == "report_before_results":
        # The other tool calls go through, and the model reports again once it has seen results.
        body, report = _without_reports(body, settings), replace(report, claim=NONE)
    elif (verdict.claim == UNSUPPORTED or verdict.needs_read_back) and settings.notice == "text":
        body = _with_notice(body, report)
    return done, *_delivered(done.body, body, report, hidden)


# --- Parts of the check -------------------------------------------------------------------------


def _record(payload: dict[str, Any], settings: ClaimCheckConfig) -> Record | None:
    roles = ToolRoles(frozenset(settings.report_tools), settings.read_back)
    try:
        return build_record(payload, roles)
    except Exception as exc:
        log.warning("claim check could not read the request: %s", type(exc).__name__)
        return None


class _ModelThenRules:
    """The rules take over when the claim model fails. If they find nothing, that proves little."""

    def __init__(self, model: ModelExtractor) -> None:
        self._model = model
        self._rules = RulesExtractor()
        self.name = "model"

    async def extract(self, answer: str, record: Record) -> Extraction:
        if record.empty:
            return self._rules.run(answer, record)  # Nothing to compare with, so don't pay.
        try:
            return await self._model.extract(answer, record)
        except (ExtractorError, ExtraCallFailed):
            self.name = self._rules.name
            return replace(self._rules.run(answer, record), incomplete=True)


def _extractor(
    settings: ClaimCheckConfig, ask: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
) -> Extractor:
    if settings.extractor == "model" and settings.model_route is not None:
        return _ModelThenRules(ModelExtractor(ask, settings.model_route))
    return RulesExtractor()


# --- What the model is told --------------------------------------------------------------------

COMPARE = (
    "Automatic check: compare every field you just read back with what the original request asked "
    "for. If something is wrong, correct it with a tool that changes the existing item, or say "
    "plainly in your answer what is wrong. Do not create a second item. Do not mention this check."
)

_PROBLEMS = {
    "tool_failed": "You say something was done, but the last {tool} call reported a failure.",
    "tool_not_called": "You say something was done, but {tool} was not called in this turn.",
    "no_tool_for_action": "You say something was done, but none of your tools can do it.",
    "invented_id": "Your report has an ID that no tool returned and nobody gave you.",
    "read_back_differs": "What was read back differs from what {tool} was asked to write.",
    "read_back_not_found": "The item that {tool} was supposed to write could not be found.",
}
_ADVICE = {
    "try_again": "{tool} failed clearly, so you may call it again if the action is still needed.",
    "first_call": "If the action is still needed and you have never done it, call {tool} now. If "
    "it was done earlier, do not call it again; say when it was done.",
    "do_not_repeat": "Do not call {tool} again: it may have worked, and it must not happen twice. "
    "Look at the result with another tool if you can, or say that the outcome is unknown.",
    "fix": "Correct the item with a tool that changes it, or say what is wrong. Do not create it "
    "again.",
    "report": "Correct the report. Do not repeat any work.",
}
_ALWAYS = (
    "Never repeat a call that already worked. If nothing more can be done, answer again and say "
    "plainly what was done, what was not done and what is unknown."
)
_READ = """\
{tool} reported success, but the result was not checked. Read it back now with {readers} and \
compare it with the original request. Then correct the item or your answer. Do not call {tool} \
again unless a tool can change or undo the first result. If none can, say what is wrong."""


def _advice(finding: Finding, record: Record) -> str | None:
    if finding.reason == "tool_failed":
        calls = [c for c in record.calls if c.name == finding.tool]
        unsafe = any(c.may_have_worked for c in calls) and not is_safe_to_repeat(finding.tool)
        return "do_not_repeat" if unsafe else "try_again"
    return {
        "tool_not_called": "first_call",
        "invented_id": "report",
        "read_back_differs": "fix",
        "read_back_not_found": "do_not_repeat",
    }.get(finding.reason)


def _repeated_action(body: dict[str, Any], record: Record) -> str | None:
    """The tool in a new answer that could do something twice, if there is one.

    The model was asked to correct itself, so it may start an action that never happened, or try
    again after a clear failure. Anything that may have worked must not run again only because the
    gateway asked."""
    message = body["choices"][0]["message"]
    for _, name, args in map(called, message.get("tool_calls") or []):
        roles = record.roles
        if name in roles.report_tools or roles.is_read(name) or is_safe_to_repeat(name):
            continue
        same_before = any(c.name == name and c.args == args for c in record.earlier)
        this_turn = any(c.name == name and c.may_have_worked for c in record.calls)
        if same_before or this_turn:
            return name
    return None


def _repeats(body: dict[str, Any], record: Record) -> bool:
    try:
        return _repeated_action(body, record) is not None
    except Exception:
        return False  # An odd answer. The check itself will report the problem.


def _feedback(
    body: dict[str, Any],
    verdict: Verdict,
    record: Record,
    settings: ClaimCheckConfig,
    asks_to_read: bool,
) -> list[dict[str, Any]]:
    """The answer and what is wrong with it, without any text from tool results."""
    lines = ["Automatic check of your answer. It has not been delivered yet."]
    for finding in verdict.findings:
        if finding.reason in _PROBLEMS:
            lines.append(_PROBLEMS[finding.reason].format(tool=f"`{finding.tool}`"))
            advice = _advice(finding, record)
            if advice is not None:
                lines.append(_ADVICE[advice].format(tool=f"`{finding.tool}`"))
    if verdict.claim == UNSUPPORTED:
        lines.append(_ALWAYS)
    if asks_to_read:
        for tool in dict.fromkeys(f.tool for f in verdict.findings if f.reason == "not_read_back"):
            readers = " or ".join(f"`{t}`" for t in settings.read_back[tool])
            lines.append(_READ.format(tool=f"`{tool}`", readers=readers))
    lines.append("Do not mention this check.")
    text = "\n".join(dict.fromkeys(lines))

    message = body["choices"][0]["message"]
    # The same thinking twice would be too much. The details are the complete form.
    thinking = "reasoning_details" if message.get("reasoning_details") else "reasoning"
    kept = ("content", "tool_calls", thinking)
    answer = {"role": "assistant", **{k: message[k] for k in kept if message.get(k)}}
    if not message.get("tool_calls"):
        return [answer, {"role": "user", "content": text}]
    # A report is a tool call, and a model expects feedback on it as that call's result.
    answer.setdefault("content", None)
    results = [
        {"role": "tool", "tool_call_id": called(c)[0], "content": text}
        for c in message["tool_calls"]
    ]
    return [answer, *results]


def _should_compare(record: Record) -> bool:
    try:
        return may_compare(record)
    except Exception:
        return False  # The check itself will report the problem.


def _plus(payload: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {**payload, "messages": [*payload["messages"], *messages]}


# --- Changing the delivered answer -------------------------------------------------------------


_THINKING = ("reasoning", "reasoning_content", "reasoning_details")


def _delivered(
    written: dict[str, Any], body: dict[str, Any], report: ClaimReport, hidden: bool
) -> tuple[dict[str, Any], ClaimReport]:
    """The body for the app, without thinking that the model would refuse in the next request.

    The newer Claude models tie each thinking block to everything before it, and answer 400 if that
    has changed. The app doesn't have our hidden messages, so thinking that followed them is
    invalid in its history. The newest thinking may be left out, and all later thinking is then
    tied to what the app has. Thinking that is still valid is never touched."""
    message = body["choices"][0]["message"]
    if not any(message.get(k) for k in _THINKING):
        return body, report
    # With more than one block, the later ones may follow text or a call that we changed.
    blocks = message.get("reasoning_details") or []
    changed = body is not written and "switchyard" not in body and len(blocks) > 1
    if not hidden and not changed:
        return body, report
    if message.get("tool_calls") and not _is_claude(body):
        return body, report  # Gemini refuses a new tool call that comes back without its thinking.
    body = deepcopy(body)
    for key in _THINKING:
        body["choices"][0]["message"].pop(key, None)
    return body, replace(report, thinking_removed=True)


def _is_claude(body: dict[str, Any]) -> bool:
    details = body["choices"][0]["message"].get("reasoning_details") or []
    formats = [str(d.get("format")) for d in details if isinstance(d, dict)]
    return "claude" in str(body.get("model")) or any("anthropic" in f for f in formats)


def _blank(body: dict[str, Any]) -> bool:
    choices = body.get("choices") or [{}]
    message = choices[0].get("message") or {}
    return not message.get("tool_calls") and not str(message.get("content") or "").strip()


def _without_reports(body: dict[str, Any], settings: ClaimCheckConfig) -> dict[str, Any]:
    body = deepcopy(body)
    message = body["choices"][0]["message"]
    message["tool_calls"] = [
        c for c in message["tool_calls"] if called(c)[1] not in settings.report_tools
    ]
    return body


def _with_notice(body: dict[str, Any], report: ClaimReport) -> dict[str, Any]:
    body = deepcopy(body)
    message = body["choices"][0]["message"]
    content = message.get("content")
    if message.get("tool_calls") or not isinstance(parse_json(as_json(content or "")), str):
        # Code will read this answer, so its text must stay valid. Add a field next to it.
        body["switchyard"] = {
            "claim": report.claim,
            "reason": report.reason,
            "notice": NOTICE,
        }
    else:
        message["content"] = f"{NOTICE}\n\n{content}"
    return body
