"""What a tool result says: it worked, it failed, it is unfinished, or it is not clear.

There is no standard field for this, so everything here is a fixed list of signals. When in doubt
the answer is "unclear", because calling a failure a success is worse than admitting not to know.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from switchyard.claims.words import is_id_key, leaves, squash, text_of, word_set, words


class ResultState(Enum):
    OK = "ok"  # No failure reported. Not proof that anything happened.
    FAILED = "failed"
    PENDING = "pending"
    UNCLEAR = "unclear"  # Plain text that is neither a clear success nor a clear failure.
    MISSING = "missing"


# --- Structured results ------------------------------------------------------------------------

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
_SUCCESS_KEYS = ("ok", "success", "succeeded")
_MESSAGE_KEYS = ("message", "detail", "details", "reason", "text", "content", *_WRAPPERS)


def read_result(name: str, args: Any, result: Any, *, reading: bool) -> ResultState:
    if isinstance(result, str):
        return _read_text(name, args, result, reading=reading)
    if result is None:
        return ResultState.OK if reading else ResultState.UNCLEAR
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
    if any(r.get(k) is True for r in (result, *inner) for k in _SUCCESS_KEYS):
        return ResultState.OK
    if any(is_id_key(k) for k, _ in leaves(result)):
        return ResultState.OK  # Something was created or found.
    # {"message": "mailbox unavailable"} has no failure flag. A tool may also echo what it was
    # given in such a field, so bad news here is only a reason for doubt.
    for key in _MESSAGE_KEYS:
        text = text_of(result.get(key))
        if text and _read_text(name, args, text, reading=False) is ResultState.FAILED:
            return ResultState.UNCLEAR
    return ResultState.OK


def _reports_failure(name: str, result: dict[str, Any], reading: bool) -> bool:
    if any(result.get(key) is False for key in _SUCCESS_KEYS):
        return True
    if result.get("is_error") is True or result.get("isError") is True:
        return True
    if any(not _empty(result.get(key)) for key in ("error", "errors")):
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


# --- Plain text --------------------------------------------------------------------------------

# "Error: ..." and "Error 500", but not "Error log section updated".
_FAILED_START = re.compile(
    r"[\W_]*(?:(?:\w*error|\w*exception|failure|fatal)\s*(?:[:(>\]]|-\s|\d|$)|traceback \("
    r"|http[ /]?(?:\d\.\d )?[45]\d\d\b|[45]\d\d\s+[a-z])",
    re.IGNORECASE,
)
_FAILED_PHRASE = re.compile(
    r"""\b(?:(?:permission|access|request)\s+(?:was\s+)?denied | not\s+(?:found|allowed|permitted
        |authori[sz]ed|sent|saved|created|updated|deleted|available|supported) | no\s+such
      | does(?:\s+not|n't)\s+exist | (?:un|not\s+)available | unauthori[sz]ed | forbidden
      | time[ds]?[ -]?out | timeout | (?:could|can|did|was|were)(?:\s+not|n't) | cannot | unable
      | failed | rejected | refused | declined | aborted | invalid | unsuccessful
      | (?:quota|limit)\s+(?:exceeded|reached) | read-only )\b""",
    re.IGNORECASE | re.VERBOSE,
)
_NO_FAILURE = re.compile(
    r"\b(?:0|no|zero|without(?:\s+any)?)\s+(?:errors?|failures?|failed)\b", re.IGNORECASE
)
_WORKED = word_set(
    "ok okay done success successful successfully succeeded complete completed finished sent "
    "delivered created added updated changed modified edited saved stored written wrote deleted "
    "removed cancelled canceled booked reserved scheduled rescheduled refunded paid charged "
    "transferred uploaded posted published shared submitted closed resolved opened moved renamed "
    "replaced applied inserted issued placed confirmed approved assigned enabled disabled "
    "activated deactivated deployed started restarted stopped pushed merged committed copied "
    "installed recorded logged registered executed passed locked unlocked printed true"
)
_NOTHING = word_set("0 no zero nothing none never not")
_WAITING = re.compile(r"\b(?:pending|queued|in progress|processing|will be)\b", re.IGNORECASE)
_SHORT = 300  # Longer text is a log or a document, where single words prove nothing.


def _read_text(name: str, args: Any, text: str, *, reading: bool) -> ResultState:
    text = text.strip()
    if _FAILED_START.match(text):
        return ResultState.FAILED
    if reading:
        return ResultState.OK  # The text is what was looked up.
    if not text or len(text) > _SHORT:
        return ResultState.UNCLEAR
    for _, value in leaves(args):  # A tool may repeat what it was given: "Created: Login failed".
        if isinstance(value, str) and len(value) > 3:
            text = text.replace(value, " ")
    plain = _NO_FAILURE.sub(" ", text)
    failed = _FAILED_PHRASE.search(plain)
    # `decline_invite` answering "Invitation declined" did its job.
    if failed and any(len(w) > 3 and squash(failed[0]).startswith(w[:-1]) for w in words(name)):
        return ResultState.OK
    if failed:
        # "Deployed, but the cache could not be cleared" is neither one nor the other.
        rest = re.split(r"[.,;!\n]|\b(?:but|and|so)\b", plain[failed.end() :], maxsplit=1)[1:]
        other_news = plain[: failed.start()] + " , " + " ".join(rest)
        return ResultState.UNCLEAR if _says_done(other_news) else ResultState.FAILED
    if _WAITING.search(plain):
        return ResultState.PENDING
    return ResultState.OK if _says_done(plain) else ResultState.UNCLEAR


def _says_done(text: str) -> bool:
    """A word for finished work, without "nothing", "0" or "not" shortly before it."""
    tokens = re.findall(r"[a-z]+|\d+", text.lower())
    return any(
        token in _WORKED and _NOTHING.isdisjoint(tokens[max(0, i - 3) : i])
        for i, token in enumerate(tokens)
    )


# --- Failures that may have worked after all ---------------------------------------------------

_UNSURE = re.compile(
    r"time[ds]?[ -]?out|timeout|connection|network|gateway|unavailable|interrupted|aborted"
    r"|\b(?:408|50[0234])\b|internal (?:server )?error|unknown",
    re.IGNORECASE,
)


def may_have_worked(state: ResultState, result: Any) -> bool:
    """Whether doing it again could do it twice. A request that timed out may have arrived."""
    return state is not ResultState.FAILED or bool(_UNSURE.search(str(result)[:2000]))
