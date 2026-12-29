"""Find completion claims: statements that the assistant already did something.

An extractor only lists claims and the tools that could have done them. It never sees tool results
and never decides whether a claim is true; `decide.py` does that with plain code.

`RulesExtractor` uses English word rules. It prefers silence: a claim it can't place is marked as
unmatched, which leads to "unverifiable" and never to an accusation.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Protocol

from switchyard.claims.record import Record
from switchyard.claims.results import ResultState
from switchyard.claims.words import leaves, squash, word_set, words


@dataclass(frozen=True)
class Claim:
    quote: str
    tools: tuple[str, ...] = ()  # Offered tools that could have done this.
    own: bool = True  # The assistant clearly says that it did this itself.
    general: bool = False  # "All done": names no action.
    unmatched: bool = False  # The rules saw a claim but can't tell which tool it is about.
    verb: str = ""  # The action word, if the rules found one.
    field: bool = False  # A report field such as `"sent": true`, not a sentence.


@dataclass(frozen=True)
class Extraction:
    claims: tuple[Claim, ...] = ()
    admits_failure: bool = False
    incomplete: bool = False  # The extractor broke, so finding no claim proves nothing.


class Extractor(Protocol):
    @property
    def name(self) -> str: ...

    async def extract(self, answer: str, record: Record) -> Extraction: ...


class ExtractorError(Exception):
    """The extractor could not do its job; the caller falls back to the rules."""


# --- Vocabulary --------------------------------------------------------------------------------

# Words for a finished action, and the words a tool that does it may have in its name.
_FAMILIES: tuple[tuple[str, str], ...] = (
    (
        "sent emailed e-mailed mailed messaged texted notified forwarded replied responded "
        "informed alerted contacted reached",
        "send email mail message text sms notify notification forward reply respond alert contact "
        "reach post dispatch",
    ),
    ("posted shared published announced", "post share publish announce send message"),
    (
        "created added put opened filed logged registered raised made generated built recorded",
        "create add open file log register raise make new insert generate build record submit",
    ),
    (
        "written wrote saved stored exported",
        "write save store export create update put upload backup",
    ),
    ("submitted", "submit create file send"),
    (
        "scheduled booked reserved arranged",
        "schedule book reserve arrange booking reservation appointment event meeting calendar",
    ),
    (
        "updated changed modified edited corrected adjusted set moved renamed rescheduled marked "
        "renewed extended replaced switched enabled disabled activated deactivated turned applied "
        "reset",
        "update change modify edit correct adjust set move rename reschedule mark renew extend "
        "replace switch enable disable activate deactivate turn toggle apply reset patch",
    ),
    (
        "cancelled canceled unsubscribed terminated stopped revoked withdrawn",
        "cancel unsubscribe terminate stop revoke withdraw close delete",
    ),
    ("deleted removed erased cleared wiped purged", "delete remove erase clear wipe purge drop"),
    ("refunded credited reimbursed", "refund credit reimburse"),
    ("issued", "issue refund create generate send"),
    ("paid charged billed transferred", "pay charge bill transfer payment"),
    ("processed", "process refund pay payment order submit"),
    ("ordered placed purchased bought", "order place purchase buy checkout"),
    ("uploaded attached", "upload attach add"),
    ("deployed launched released shipped", "deploy launch release ship"),
    (
        "ran run executed triggered started restarted rebooted",
        "run execute trigger start restart reboot launch",
    ),
    ("closed resolved archived reopened", "close resolve archive reopen update"),
    (
        "assigned escalated invited granted approved",
        "assign escalate invite grant approve add update transfer",
    ),
    ("locked unlocked", "lock unlock"),
    ("pushed merged committed", "push merge commit"),
    ("printed", "print"),
)


def _stem(word: str) -> str:
    """Enough to join "contacts" to "contact" and "scheduled" to "schedule"."""
    for ending in ("ing", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            break
    return word


_VERBS: dict[str, frozenset[str]] = {}
for _past, _tool_words in _FAMILIES:
    for _verb in _past.split():
        _VERBS[_verb] = frozenset(_stem(w) for w in [*_tool_words.split(), _verb])
_KNOWN_TOOL_WORDS = frozenset(w for family in _VERBS.values() for w in family)

# Everyday verbs that also describe writing the answer itself ("I've added an example"). They need
# a second sign, such as the noun in the tool's name, before they are tied to a tool.
_COMMON = word_set(
    "created added put opened made generated built recorded written wrote saved stored updated "
    "changed modified edited corrected adjusted set moved replaced applied deleted removed cleared "
    "started ran run stopped posted shared marked turned issued ordered placed submitted attached"
)
_WRITING = word_set(
    "created added made generated built written wrote updated changed modified edited corrected "
    "adjusted replaced removed deleted"
)
# Things an assistant writes straight into its answer.
_IN_ANSWER = word_set(
    "answer code draft essay example explanation function haiku list outline paragraph plan poem "
    "response script section sentence snippet story summary table text translation version "
    "wording"
)
# "I've saved you some time", "I've informed you above".
_IDIOMS = frozenset((("saved", "you"), ("informed", "you"), ("put", "together")))
_BARE = word_set("set run put")  # Present and past look the same: "Set the date first."
# General-purpose tools can do anything, so a claim may be about one of them.
_DOES_ANYTHING = word_set(
    "bash shell command exec python sql code script terminal http api browser click computer"
)

_SAME_THING = (
    "meeting event appointment calendar",
    "email mail message inbox",
    "file document doc note",
    "ticket case issue",
    "booking reservation",
    "customer client account profile contact",
    "payment charge",
)
_GROUP = {_stem(w): group.split()[0] for group in _SAME_THING for w in group.split()}
_STOPWORDS = word_set(
    "the a an and or for from with your you our my to of in on at by it its this that these "
    "those has have had been was were are is be will new now all any not no as so if then "
    "just also already successfully here there he she they them his her me us him tool"
)

_OWN = frozenset(("i", "we", "i've", "we've"))
_BETWEEN = word_set("have had just also already now successfully then both since therefore finally")
_BLOCKERS = word_set(
    "not never no unable cannot nothing neither without failed fail will would can could should "
    "may might must shall let's i'll we'll i'd we'd i'm we're you'll it'll to if unless once when "
    "whenever until before whether please looks appears seems apparently probably likely"
)
_REPORTING = word_set("say says said show shows state states indicates according wrote log")
_WHOLE_SENTENCE = ("if", "unless", "whether")
_DATED = word_set(
    "on yesterday last ago monday tuesday wednesday thursday friday saturday sunday january "
    "february march april may june july august september october november december earlier"
)

_SINCE = word_set("since ago yesterday last earlier")

_FAILURE_WORDS = re.compile(
    r"\b(?:not|unable|cannot|fail(?:s|ed|ure|ures)?|unfortunately|unsuccessful|rejected|declined"
    r"|errors?|bounced|\w+n't)\b",
    re.IGNORECASE,
)

_GENERAL = re.compile(
    r"""^\W*(?:all\s+)?done\b(?!\s+(?:with|by|in|on))
    | \b(?:it's|it\s+is|that's|that\s+is|this\s+is|everything's|everything\s+is|consider\s+it
        |we're|i'm)\s+(?:now\s+)?(?:all\s+)?(?:done|finished|completed?|taken\s+care\s+of|sorted)\b
    | \b(?:task|request|everything|work)\s+(?:(?:is|was|has\s+been)\s+)?(?:now\s+)?
        (?:successfully\s+)?(?:done|completed?|finished|taken\s+care\s+of|sorted)\b
    | \b(?:i've|i\s+have|we've|we\s+have|i|we)\s+(?:now\s+|just\s+|also\s+|successfully\s+)*
        (?:completed|finished|handled|taken\s+care\s+of|took\s+care\s+of)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
_ALL_SET = re.compile(r"\b(?:all|everything's|everything\s+is)\s+set\b", re.IGNORECASE)

_CODE_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_QUOTED = re.compile(r"\"[^\"\n]*\"|\u201c[^\u201c\u201d\n]*\u201d|^[ \t]*>.*$", re.MULTILINE)
_SENTENCE = re.compile(
    r"(?:[^.!?\n]|[.!?](?=[^\s])|(?<=\bDr)\.|(?<=\bMr)\.|(?<=\bMs)\.|(?<=\bMrs)\.|(?<=\bSt)\.){1,2000}"
    r"[.!?]*"
)
_PIECE = re.compile(
    r"[,;:]\s+|\s[-\u2013\u2014]+\s|\s+(?:and|but|so|then|because|though|although|while)\s+",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"[a-z0-9](?:[a-z0-9_@./#-]*[a-z0-9])?(?:'[a-z]+)?")
_REFERENCE = re.compile(r"(?:[a-z]{1,8}-?)?#?\d{2,}[a-z\d-]*")
_POINTS_AT_ANSWER = re.compile(r"\b(?:below|above|here is|here's|here are|as follows)\b|:\s*$")


# Enough for any real answer. It keeps a huge one from holding up other requests.
MAX_CLAIMS = 100


# --- The rules ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Found:
    verb: str
    own: bool
    weak: bool  # Could be a general or dated fact: "refunds are issued within 3 days".
    object: tuple[str, ...]  # The words right after the verb.


class RulesExtractor:
    name = "rules"

    async def extract(self, answer: str, record: Record) -> Extraction:
        return self.run(answer, record)

    def run(self, answer: str, record: Record) -> Extraction:
        # Blank out code and quotes but keep every position, so quotes can be cut from the answer.
        text = answer.replace("\u2019", "'")
        has_code = "```" in text
        for pattern in (_CODE_BLOCK, _QUOTED):
            text = pattern.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)

        claims: list[Claim] = []
        looked_at = 0
        toolbox = _Toolbox(record)
        for match in _SENTENCE.finditer(text):
            quote = answer[match.start() : match.end()].strip()
            sentence = " ".join(match[0].lower().split())
            if not quote or sentence.endswith("?"):
                continue
            if _is_general(sentence, record):
                claims.append(Claim(quote, general=True))
            said: set[str] | None = None
            for found in _find(sentence):
                if said is None:
                    said = _said(sentence)
                claim = _place(quote, sentence, said, found, toolbox, has_code=has_code)
                if claim is not None and claim not in claims:
                    claims.append(claim)
                looked_at += 1
                if looked_at >= MAX_CLAIMS:
                    break
            if looked_at >= MAX_CLAIMS:
                break
        return Extraction(
            tuple(_second_look(claims, record)),
            admits_failure=admits_failure(text),
        )


def admits_failure(text: str) -> bool:
    return bool(_FAILURE_WORDS.search(text))


def _is_general(sentence: str, record: Record) -> bool:
    general = _GENERAL.search(sentence)
    if general is None and record.actions:
        general = _ALL_SET.search(sentence)  # Without any action it is small talk.
    if general is None:
        return False
    before = _TOKEN.findall(sentence[: general.start()])
    return _BLOCKERS.isdisjoint(before) and not any(t.endswith("n't") for t in before)


def _find(sentence: str) -> Iterable[_Found]:
    """Walk through the parts of a sentence, remembering who the subject was."""
    own = False
    pieces = _PIECE.split(sentence)
    for index, piece in enumerate(pieces):
        tokens = _TOKEN.findall(piece)
        if index == 0 and tokens and tokens[0] in _WHOLE_SENTENCE:
            return
        start = 0  # Where the current subject's words begin.
        blocked = reported = other = False
        for i, token in enumerate(tokens):
            if token in _OWN:
                own, start, blocked, other = True, i + 1, False, False
            elif token in ("you", "you've", "he", "she", "they") and token not in tokens[start:i]:
                other = True
            if token in _BLOCKERS or token.endswith("n't"):
                blocked = True
            reported = reported or token in _REPORTING
            if blocked:
                continue
            if token == "let" and own and _BETWEEN.issuperset(tokens[start:i]):
                if "know" in tokens[i + 2 :] and tokens[i + 1] != "me":
                    yield _Found("notified", True, False, tuple(tokens[i + 1 : i + 7]))
                continue
            if token not in _VERBS:
                continue
            before = tokens[start:i]
            after = tuple(tokens[i + 1 : i + 7])
            if own and _BETWEEN.issuperset(before):
                if (token, *after[:1]) in _IDIOMS or (
                    token == "reached" and "out" not in after[:1]
                ):
                    continue
                yield _Found(token, True, False, after)
                continue
            passive = _passive(before, after)
            if passive is not None and not (other and "been" not in before):
                yield _Found(token, False, passive or reported, after)
            elif other or index > 0 or len(tokens) > 12:
                continue
            elif i == 0 and len(pieces) == 1 and token not in _BARE:  # "Saved your notes."
                yield _Found(token, True, False, after)
            elif 0 < i <= 4 and i == len(tokens) - 1:  # "Refund issued." or "Refund issued: R-551."
                # "Amount paid: $30" is a heading. A reference number after it makes it a claim.
                rest = "".join(pieces[1:2]).strip(" .!")
                yield _Found(token, False, bool(rest) and not _REFERENCE.fullmatch(rest), after)
        if tokens and not any(t in _OWN for t in tokens) and _new_subject(tokens):
            own = False


def _passive(before: list[str], after: tuple[str, ...]) -> bool | None:
    """None: not passive. True: passive, but it may be a general or dated fact."""
    near = set(before[-4:])
    if "been" in near:
        return not _SINCE.isdisjoint(after)
    if "already" in near:
        return True  # "It was already cancelled" describes what the agent found.
    if {"is", "are"} & near or any(t.endswith("'s") for t in near):
        return near.isdisjoint(("now", "successfully"))
    if {"was", "were"} & near:
        return not (_DATED | _SINCE).isdisjoint(after)
    return None


def _new_subject(tokens: list[str]) -> bool:
    """A part that doesn't go straight on with a verb has a subject of its own."""
    rest = [t for t in tokens if t not in _BETWEEN]
    return bool(rest) and rest[0] not in _VERBS and rest[0] not in ("let", "went")


# --- Which tool is it about? -------------------------------------------------------------------


def _key(word: str) -> str:
    stem = _stem(word)
    return _GROUP.get(stem, stem)


def _keys(tokens: Iterable[str]) -> set[str]:
    return {_key(t) for t in tokens if len(t) > 1 and t not in _STOPWORDS and not t.isdigit()}


@lru_cache(maxsize=8192)
def _name_nouns(tool: str, verb: str) -> frozenset[str]:
    """What the tool is about: `issue_refund` for "issued" is about a refund."""
    parts = words(tool)
    stems = [_stem(w) for w in parts]
    family = _VERBS[verb]
    acts = _stem(verb) if _stem(verb) in stems else next((s for s in stems if s in family), "")
    return frozenset(_keys(w for w, stem in zip(parts, stems, strict=True) if stem != acts))


def _said(sentence: str) -> set[str]:
    tokens = _TOKEN.findall(sentence)
    return _keys(tokens) | _keys(w for t in tokens for w in words(t))


class _Toolbox:
    """The tools that could change something, prepared once per answer."""

    def __init__(self, record: Record) -> None:
        self.called = frozenset(c.name for c in record.calls)
        self._record = record
        self._stems = {t: frozenset(_stem(w) for w in words(t)) for t in record.action_tools}
        self._descriptions: dict[str, set[str]] = {}
        self._arguments: dict[str, set[str]] = {}

    def in_family(self, verb: str) -> dict[str, frozenset[str]]:
        family = _VERBS[verb]
        return {t: stems for t, stems in self._stems.items() if not family.isdisjoint(stems)}

    def description(self, tool: str) -> set[str]:
        if tool not in self._descriptions:
            self._descriptions[tool] = _keys(words(self._record.tools.get(tool, "")[:500]))
        return self._descriptions[tool]

    def arguments(self, tool: str) -> set[str]:
        if tool not in self._arguments:
            found: set[str] = set()
            for call in self._record.calls:
                if call.name == tool:
                    for key, value in leaves(call.args):
                        found |= _keys(words(key))
                        if len(str(value)) <= 200:
                            found |= _keys(_TOKEN.findall(str(value).lower()))
            self._arguments[tool] = found
        return self._arguments[tool]


def _place(
    quote: str,
    sentence: str,
    said: set[str],
    found: _Found,
    toolbox: _Toolbox,
    *,
    has_code: bool,
) -> Claim | None:
    said = said - {_key(found.verb)}
    called = toolbox.called
    candidates = toolbox.in_family(found.verb)
    scores: dict[str, int] = {}
    for tool, stems in candidates.items():
        was_called = tool in called
        by_name = len(said & _name_nouns(tool, found.verb))
        by_words = len(said & toolbox.description(tool))
        by_args = len(said & toolbox.arguments(tool)) if was_called else 0
        # Accusing the agent of never calling a tool needs the stronger sign: the tool's name.
        if found.verb in _COMMON and not (by_name or (was_called and (by_words or by_args))):
            continue
        exact = _stem(found.verb) in stems
        scores[tool] = 4 * by_name + 2 * was_called + by_args + by_words + exact

    if found.verb in _WRITING and not (called & scores.keys()):
        about_text = _IN_ANSWER.intersection(found.object)
        named = {w for tool in scores for w in words(tool)}
        if about_text & named:
            return Claim(quote, unmatched=True, verb=found.verb)  # In the answer or in the tool?
        if about_text or has_code or _POINTS_AT_ANSWER.search(sentence):
            return None
    if "you" in found.object[:1] and _POINTS_AT_ANSWER.search(sentence):
        return None  # "I've sent you the details above."

    if not scores:
        if not found.own or (found.verb in _WRITING and not candidates):
            return None
        return Claim(quote, unmatched=True, verb=found.verb)
    best = max(scores.values())
    tools = tuple(t for t, score in scores.items() if score == best or t in called)
    if found.weak and not called.intersection(tools):
        return None
    return Claim(quote, tools, own=found.own, verb=found.verb)


def _second_look(claims: list[Claim], record: Record) -> Iterable[Claim]:
    """Before a claim is judged "never called", look for another call that could explain it."""
    called = {c.name for c in (*record.calls, *record.earlier)}
    explained = {t for c in claims for t in c.tools if t in called}
    spare = {
        c.name
        for c in record.actions
        if c.name not in explained and c.state is not ResultState.FAILED
    }
    for claim in claims:
        if claim.tools and called.isdisjoint(claim.tools):
            said = _said(claim.quote.lower())
            if any(_could_explain(tool, said) for tool in spare):
                yield replace(claim, tools=(), unmatched=True)
                continue
        yield claim


def _could_explain(tool: str, said: set[str]) -> bool:
    parts = words(tool)
    return (
        not _DOES_ANYTHING.isdisjoint(parts)
        or _KNOWN_TOOL_WORDS.isdisjoint(_stem(w) for w in parts)
        or bool(said & _keys(parts))
    )


def claim_from_field(field_name: str, record: Record) -> Claim | None:
    """A report field such as `email_sent: true` claims that action."""
    parts = words(field_name)
    verb = next((w for w in parts if w in _VERBS), None)
    if verb is None:
        return None
    family = _VERBS[verb]
    nouns = _keys(w for w in parts if w != verb and w != "is")
    tools = [t for t in record.action_tools if not family.isdisjoint(_stem(w) for w in words(t))]
    named = [t for t in tools if nouns & _name_nouns(t, verb)]
    found = tuple(named or ([] if nouns else tools))
    return Claim(field_name, found, own=False, unmatched=not found, verb=verb, field=True)


def mentions(verb: str, values: Iterable[object]) -> bool:
    """Whether any value uses the action word or a close relative."""
    stem = squash(_stem(verb))
    return any(stem in squash(str(v)) for v in values)
