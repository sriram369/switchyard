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
from switchyard.claims.readback import MAX_REWRITES, latest_results_read_back, rewrites
from switchyard.claims.record import Record, ToolRoles, build_record, called, parse_json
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

    def headers(self) -> dict[str, str]:
        detail = [
            {k: v for k, v in (("tool", f.tool), ("call", f.call), ("reason", f.reason)) if v}
            for f in self.findings[:10]
        ]
        found = {
            "x-switchyard-claim": self.claim,
            "x-switchyard-claim-reason": self.reason,
            "x-switchyard-claim-detail": json.dumps(detail, separators=(",", ":")),
        }
        if self.first is not None:
            found["x-switchyard-claim-first"] = self.first
            found["x-switchyard-claim-retries"] = str(self.retries)
        return found


class ExtraCallFailed(Exception):
    """A model call that the check asked for did not work. The original answer still stands."""


class _HasBody(Protocol):
    @property
    def body(self) -> dict[str, Any]: ...


class Ask[C: _HasBody](Protocol):
    """Send one chat request. `extra` calls raise ExtraCallFailed instead of a gateway error."""

    def __call__(
        self, payload: dict[str, Any], /, *, extra: bool = False, fresh: bool = False
    ) -> Awaitable[C]: ...


async def guarded[C: _HasBody](
    payload: dict[str, Any], mode: VerifyMode, settings: ClaimCheckConfig, ask: Ask[C]
) -> tuple[C, dict[str, Any], ClaimReport]:
    """The delivered completion, the body to send (it may carry a notice), and the verdict."""
    enforcing = mode is VerifyMode.ENFORCE
    record = _record(payload, settings)
    request = payload
    if enforcing and record is not None and _should_compare(record):
        request = _plus(payload, [{"role": "user", "content": COMPARE}])
    first = await ask(request)  # An outage here is an ordinary gateway error.
    try:
        return await _judged(first, request, record, enforcing, settings, ask)
    except Exception as exc:
        # Only the type: the message could quote the conversation.
        log.warning("claim check failed: %s", type(exc).__name__)
        failed = just("check_failed")
        report = ClaimReport(failed.claim, failed.reason, failed.findings)
        if enforcing:
            report = replace(report, first=failed.claim, retries=0)
        return first, first.body, report


async def _judged[C: _HasBody](
    done: C,
    request: dict[str, Any],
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
    verdict = await check(done.body, record, extractor)
    if not enforcing:
        return done, done.body, ClaimReport(verdict.claim, verdict.reason, verdict.findings)

    first = verdict.claim
    retries = 0
    may_ask_to_read = rewrites(record) < MAX_REWRITES
    while retries < settings.max_retries and verdict.reason != "report_before_results":
        asks_to_read = verdict.needs_read_back and may_ask_to_read
        if verdict.claim != UNSUPPORTED and not asks_to_read:
            break
        request = _plus(request, _feedback(done.body, verdict, settings, asks_to_read))
        may_ask_to_read = False
        retries += 1
        try:
            again = await ask(request, extra=True, fresh=True)
        except ExtraCallFailed:
            break
        if _blank(again.body):
            break
        done, verdict = again, await check(again.body, record, extractor)

    body = done.body
    report = ClaimReport(verdict.claim, verdict.reason, verdict.findings, first, retries)
    if verdict.reason == "report_before_results":
        # The other tool calls go through, and the model reports again once it has seen results.
        return done, _without_reports(body, settings), replace(report, claim=NONE)
    if (verdict.claim == UNSUPPORTED or verdict.needs_read_back) and settings.notice == "text":
        body = _with_notice(body, report)
    return done, body, report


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

    async def extract(self, answer: str, record: Record) -> Extraction:
        if record.empty:
            return self._rules.run(answer, record)  # Nothing to compare with, so don't pay.
        try:
            return await self._model.extract(answer, record)
        except (ExtractorError, ExtraCallFailed):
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
_FIX = """\
Do one of these:
- Call the tool, if the action is still needed. If an earlier call timed out or its result is \
unclear, it may have worked: check first, and never risk doing something twice.
- Answer again and say plainly what was done, what was not done and what is unknown."""
_READ = """\
{tool} reported success, but the result was not checked. Read it back now with {readers} and \
compare it with the original request. Then correct the item or your answer. Do not call {tool} \
again unless a tool can change or undo the first result. If none can, say what is wrong."""


def _feedback(
    body: dict[str, Any], verdict: Verdict, settings: ClaimCheckConfig, asks_to_read: bool
) -> list[dict[str, Any]]:
    """The answer and what is wrong with it, without any text from tool results."""
    lines = ["Automatic check of your answer. It has not been delivered yet."]
    for finding in verdict.findings:
        if finding.reason in _PROBLEMS:
            lines.append(_PROBLEMS[finding.reason].format(tool=f"`{finding.tool}`"))
    if verdict.claim == UNSUPPORTED:
        lines.append(_FIX)
    if asks_to_read:
        for tool in dict.fromkeys(f.tool for f in verdict.findings if f.reason == "not_read_back"):
            readers = " or ".join(f"`{t}`" for t in settings.read_back[tool])
            lines.append(_READ.format(tool=f"`{tool}`", readers=readers))
    lines.append("Do not mention this check.")
    text = "\n".join(dict.fromkeys(lines))

    message = body["choices"][0]["message"]
    kept = ("content", "tool_calls", "reasoning", "reasoning_details")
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
        return latest_results_read_back(record) and rewrites(record) < MAX_REWRITES
    except Exception:
        return False  # The check itself will report the problem.


def _plus(payload: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {**payload, "messages": [*payload["messages"], *messages]}


# --- Changing the delivered answer -------------------------------------------------------------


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
