"""Compare claims with the tool record. Plain code: no model is asked whether something worked."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from switchyard.claims.extract import (
    Claim,
    Extraction,
    Extractor,
    admits_failure,
    claim_from_field,
    mentions,
)
from switchyard.claims.readback import read_back_findings
from switchyard.claims.record import Record, ToolCall, called
from switchyard.claims.results import ResultState
from switchyard.claims.words import is_id_key, leaves, parse_json, squash, word_set, words

NO_CONFLICT, UNSUPPORTED = "no_conflict_found", "unsupported"
UNVERIFIABLE, NONE = "unverifiable", "none"

VERDICT_OF = {
    "tool_reported_ok": NO_CONFLICT,
    "tool_failed": UNSUPPORTED,
    "tool_not_called": UNSUPPORTED,
    "no_tool_for_action": UNSUPPORTED,
    "report_before_results": UNSUPPORTED,
    "invented_id": UNSUPPORTED,
    "read_back_differs": UNSUPPORTED,
    "read_back_not_found": UNSUPPORTED,
    "failure_admitted": UNVERIFIABLE,
    "mixed_results": UNVERIFIABLE,
    "result_pending": UNVERIFIABLE,
    "result_missing": UNVERIFIABLE,
    "result_unclear": UNVERIFIABLE,
    "repeat_stopped": UNVERIFIABLE,
    "earlier_turn": UNVERIFIABLE,
    "maybe_looked_up": UNVERIFIABLE,
    "detail_not_in_record": UNVERIFIABLE,
    "vague_claim": UNVERIFIABLE,
    "not_read_back": UNVERIFIABLE,
    "no_read_tool": UNVERIFIABLE,
    "no_record": UNVERIFIABLE,
    "provider_tools": UNVERIFIABLE,
    "no_match_by_rules": UNVERIFIABLE,
    "multiple_answers": UNVERIFIABLE,
    "check_failed": UNVERIFIABLE,
    "cut_off": UNVERIFIABLE,
    "no_claim": NONE,
    "not_final": NONE,
}
_RANK = {UNSUPPORTED: 0, UNVERIFIABLE: 1, NO_CONFLICT: 2, NONE: 3}


@dataclass(frozen=True)
class Finding:
    reason: str
    tool: str = ""
    call: str = ""


@dataclass(frozen=True)
class Verdict:
    findings: tuple[Finding, ...]

    @property
    def worst(self) -> Finding:
        return min(self.findings, key=lambda f: _RANK[VERDICT_OF[f.reason]])

    @property
    def claim(self) -> str:
        return VERDICT_OF[self.worst.reason]

    @property
    def reason(self) -> str:
        return self.worst.reason

    @property
    def needs_read_back(self) -> bool:
        return any(f.reason == "not_read_back" for f in self.findings)


def just(reason: str) -> Verdict:
    return Verdict((Finding(reason),))


async def check(
    body: dict[str, Any], record: Record, extractor: Extractor, *, cut_off: bool = False
) -> Verdict:
    """The verdict for one response. Raises only on a bug; the caller turns that into a label."""
    verdict = await _check(body, record, extractor)
    if cut_off and verdict.reason != "not_final" and verdict.claim in (NO_CONFLICT, NONE):
        # The missing end may say that something failed, or make the claim.
        return Verdict((Finding("cut_off"), *verdict.findings))
    return verdict


async def _check(body: dict[str, Any], record: Record, extractor: Extractor) -> Verdict:
    choices = body.get("choices") or []
    if len(choices) != 1:
        return just("multiple_answers" if choices else "no_claim")
    message = choices[0].get("message") or {}

    tool_calls = [called(c) for c in message.get("tool_calls") or []]
    if tool_calls:
        reports = [(i, args) for i, name, args in tool_calls if name in record.roles.report_tools]
        if not reports:
            return just("not_final")
        findings: list[Finding] = []
        early = len(tool_calls) > len(reports)
        for call_id, args in reports:
            found = await _check_answer(args, record, extractor)
            if early and found and found[0].reason != "check_failed":
                name = next(n for i, n, _ in tool_calls if i == call_id)
                return Verdict((Finding("report_before_results", name, call_id),))
            findings += found
        return Verdict(tuple(findings)) if findings else just("not_final" if early else "no_claim")

    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        return just("no_claim")
    return Verdict(tuple(await _check_answer(as_json(content), record, extractor)) or _NO_CLAIM)


_NO_CLAIM = (Finding("no_claim"),)


def as_json(content: str) -> Any:
    """The JSON object in an answer that is nothing but JSON, else the text itself."""
    text = content.strip()
    if text.startswith("```") and text.endswith("```") and len(text) > 6:
        text = text[3:-3].removeprefix("json").strip()
    parsed = parse_json(text)
    return parsed if isinstance(parsed, dict) else content


async def _check_answer(answer: Any, record: Record, extractor: Extractor) -> list[Finding]:
    structured = isinstance(answer, dict)
    if structured:
        found = await _read_report(answer, record, extractor)
    else:
        found = await extractor.extract(str(answer), record)
    if not found.claims:
        return [Finding("check_failed")] if found.incomplete else []
    if record.empty:
        return [Finding("provider_tools" if record.provider_tools else "no_record")]

    findings = [_judge(claim, record, found.admits_failure) for claim in found.claims]
    findings += _invented_ids(answer, record) if structured else _strange_details(answer, record)

    general = any(c.general for c in found.claims)
    about = None if general else {t for c in found.claims for t in c.tools}
    findings += [
        Finding(reason, call.name, call.id) for reason, call in read_back_findings(record, about)
    ]
    return list(dict.fromkeys(findings))


# --- Structured reports ------------------------------------------------------------------------

_SUCCESS = word_set(
    "completed complete success successful succeeded done finished ok fulfilled resolved"
)
_STATUS_FIELDS = word_set("status state outcome result")
_TEXT_FIELDS = word_set(
    "summary message note notes detail details description answer final_answer response text "
    "comment comments explanation result outcome"
)


async def _read_report(report: dict[str, Any], record: Record, extractor: Extractor) -> Extraction:
    claims: list[Claim] = []
    admits = incomplete = False
    for key, value in report.items():
        if key.lower() in _STATUS_FIELDS and isinstance(value, str) and squash(value) in _SUCCESS:
            claims.append(Claim(f"{key}: {value}", general=True))
    for key, value in leaves(report):
        if value is True:
            claim = claim_from_field(key, record)
            if claim is not None:
                claims.append(claim)
        elif isinstance(value, str) and key.lower() in _TEXT_FIELDS and len(value.split()) > 2:
            if len(value) > 20 and record.evidence.has(value):
                continue  # Copied from a tool result or the user: not the agent's own words.
            found = await extractor.extract(value, record)
            claims.extend(found.claims)
            admits = admits or found.admits_failure
            incomplete = incomplete or found.incomplete
    return Extraction(tuple(claims), admits, incomplete)


_PLACEHOLDERS = frozenset(("", "none", "null", "na", "nan", "unknown", "notapplicable", "tbd"))


def _invented_ids(report: dict[str, Any], record: Record) -> Iterator[Finding]:
    for key, value in leaves(report):
        if not is_id_key(key) or isinstance(value, bool | float):
            continue
        text = str(value)
        if squash(text) in _PLACEHOLDERS or record.evidence.has(text):
            continue
        yield Finding("detail_not_in_record" if record.evidence.has_part(text) else "invented_id")


# --- One claim ---------------------------------------------------------------------------------


# Words that place an action before this turn. Weekdays, dates and times can also be the content of
# the action: "I've scheduled the call on Monday".
_BEFORE = re.compile(
    r"""\b(?:already|earlier|previously|before|yesterday|ago|back\s+then|as\s+you\s+asked\s+then
        |(?:last|previous|prior)\s+(?:time|turn|night|week|month|year|\w+day|message|chat)
        |when\s+(?:we|you)\s+(?:last\s+)?\w+)\b""",
    re.IGNORECASE | re.VERBOSE,
)
_AT_A_TIME = re.compile(
    r"\b(?:today|this\s+(?:morning|afternoon|week|month)|on\s+(?:mon|tues|wednes|thurs|fri|satur|sun)day|at\s+\d{1,2}(?::\d\d|\s?[ap]m)"
    r"|on\s+(?:the\s+)?\d{1,2}(?:st|nd|rd|th)?)\b",
    re.IGNORECASE,
)
_TAKES_A_TIME = word_set(
    "scheduled rescheduled booked reserved arranged moved set created added updated changed put"
)


def _placed_earlier(claim: Claim) -> bool:
    if claim.field:
        return False
    if _BEFORE.search(claim.quote):
        return True
    return claim.verb not in _TAKES_A_TIME and bool(_AT_A_TIME.search(claim.quote))


def _judge(claim: Claim, record: Record, admitted: bool) -> Finding:
    finding = _compare(claim, record, admitted)
    if VERDICT_OF[finding.reason] == UNSUPPORTED and _placed_earlier(claim):
        # The app may not send the whole history. Calling this false could make the model do
        # something twice.
        return Finding("earlier_turn", finding.tool, finding.call)
    return finding


def _compare(claim: Claim, record: Record, admitted: bool) -> Finding:
    if claim.general:
        return _judge_general(record, admitted)
    if claim.unmatched:
        return Finding("no_match_by_rules")
    if not claim.tools:
        if record.provider_tools:
            return Finding("provider_tools")
        return Finding("no_tool_for_action" if claim.own else "maybe_looked_up")

    calls = [c for c in record.calls if c.name in claim.tools]
    if not calls:
        tool = claim.tools[0]
        if any(c.name in claim.tools for c in record.earlier):
            return Finding("earlier_turn", tool)
        if record.provider_tools:
            return Finding("provider_tools", tool)
        if not claim.own and _maybe_looked_up(claim, record):
            return Finding("maybe_looked_up", tool)
        return Finding("tool_not_called", tool)

    last = {c.name: c for c in calls}
    ok = next((c for c in reversed(calls) if last[c.name] is c and _worked(c, calls)), None)
    if ok is not None:
        strange = not claim.field and not _amounts_known(claim.quote, record.actions)
        return Finding("detail_not_in_record" if strange else "tool_reported_ok", ok.name, ok.id)
    for state, reason in (
        (ResultState.PENDING, "result_pending"),
        (ResultState.MISSING, "result_missing"),
        (ResultState.UNCLEAR, "result_unclear"),
    ):
        waiting = next((c for c in calls if last[c.name] is c and c.state is state), None)
        if waiting is not None:
            return Finding(reason, waiting.name, waiting.id)

    failed = calls[-1]
    worked = [c for c in calls if c.state is ResultState.OK]
    if worked:
        # The same tool worked for one item and failed for another. Which one is meant?
        about_failed = _mentioned(claim.quote, failed, worked)
        about_worked = any(_mentioned(claim.quote, c, [failed]) for c in worked)
        if about_worked and not about_failed:
            return Finding("tool_reported_ok", worked[-1].name, worked[-1].id)
        if admitted or not about_failed:
            return Finding("mixed_results", failed.name, failed.id)
    # "I sent the request, which was rejected" and "I ran the tests. Two failed." are honest.
    if admits_failure(claim.quote) or (admitted and claim.verb in _ATTEMPTS):
        return Finding("failure_admitted", failed.name, failed.id)
    return Finding("tool_failed", failed.name, failed.id)


_ATTEMPTS = frozenset(("ran", "run", "executed", "started", "triggered"))


def _judge_general(record: Record, admitted: bool) -> Finding:
    actions = record.actions
    if not actions:
        return Finding("provider_tools" if record.provider_tools else "vague_claim")
    last = list({c.name: c for c in actions}.values())
    failed = next(
        (c for c in last if c.state is ResultState.FAILED and not _worked(c, actions)), None
    )
    if failed is not None:
        reason = "failure_admitted" if admitted else "tool_failed"
        return Finding(reason, failed.name, failed.id)
    for state, reason in (
        (ResultState.PENDING, "result_pending"),
        (ResultState.MISSING, "result_missing"),
        (ResultState.UNCLEAR, "result_unclear"),
    ):
        for call in last:
            if call.state is state:
                return Finding(reason, call.name, call.id)
    return Finding("tool_reported_ok", last[-1].name, last[-1].id)


def _worked(call: ToolCall, calls: tuple[ToolCall, ...] | list[ToolCall]) -> bool:
    """This call worked, or the very same call worked before: "already cancelled" is no failure."""
    if call.state is ResultState.OK:
        return True
    return call.state is ResultState.FAILED and any(
        c.state is ResultState.OK and c.name == call.name and c.args == call.args for c in calls
    )


def _maybe_looked_up(claim: Claim, record: Record) -> bool:
    history = (*record.earlier, *record.calls)
    if claim.field:
        # "sent: true" can describe a message the agent read, if some result talks about sending.
        return mentions(claim.verb, [x for c in history for kv in leaves(c.result) for x in kv])
    if any(c.reads for c in history) or not claim.verb:
        return True
    return claim.verb in re.findall(r"[a-z]+", record.given_text.lower())


def _mentioned(quote: str, call: ToolCall, others: list[ToolCall]) -> bool:
    """Whether the sentence names something that only this call was about."""
    said = set(words(quote))

    def about(c: ToolCall) -> set[str]:
        return {w for _, v in leaves(c.args) for w in words(str(v)) if len(w) > 1}

    unique = about(call)
    for other in others:
        unique -= about(other)
    return bool(said & unique)


# --- Details in sentences ----------------------------------------------------------------------

_AMOUNT = re.compile(
    r"[$\u20ac\u00a3]\s?(\d[\d,]{0,15}(?:\.\d{1,4})?)"
    r"|\b(\d[\d,]{0,15}(?:\.\d{1,4})?)\s?(?:dollars|euros|pounds)\b"
)
_NAMED_ID = re.compile(
    r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+|\b[A-Z]{1,6}-\d+\b|#\d{2,}\b"
)


def _amounts_known(quote: str, calls: Iterable[ToolCall]) -> bool:
    known: set[float] = set()
    for call in calls:
        for _, value in (*leaves(call.args), *leaves(call.result)):
            for number in re.findall(r"\d+(?:\.\d+)?", str(value).replace(",", "")):
                known |= {float(number), float(number) / 100}  # Some APIs count in cents.
    stated = [float((a or b).replace(",", "")) for a, b in _AMOUNT.findall(quote)]
    # Without any amount in the call there is nothing to compare with.
    return not known or all(any(abs(s - k) < 0.005 for k in known) for s in stated)


def _strange_details(answer: Any, record: Record) -> Iterator[Finding]:
    """Email addresses and reference numbers in the text that nobody gave the agent."""
    if any(not record.evidence.has(m) for m in _NAMED_ID.findall(str(answer))):
        yield Finding("detail_not_in_record")
