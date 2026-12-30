"""The spending cap of `switchyard start` (ADR 0010).

Before each call to a model, the highest cost it can have is put on hold. The real cost replaces it
once it is known. If it never is, the amount on hold stays counted. So requests at the same time
can't pass the cap together, and a crash can't hide spending.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import sqlite3
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from switchyard.config import Target
from switchyard.prompt_cache import asks_for_long_cache
from switchyard.providers.base import ProviderError

log = logging.getLogger("switchyard.spending")

DEFAULT_CAP_USD = 1.00
# The longest answer when the app sets no limit. Without one, a single answer can have 128,000
# tokens, which is $1.28 with Claude Sonnet 5.6.
MAX_ANSWER_TOKENS = 16_000
# A picture or a file. Its size in bytes says little about its tokens.
ATTACHMENT_TOKENS = 5_000
# As soon as a request has tools, the maker of the model adds a text of its own to the prompt. For
# Claude that is 285 tokens with Opus 5.6, and 804 at most (Opus 4.7, when a tool call is forced):
# https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview#pricing
# Other makers don't say how much they add, so this counts for every model.
TOOL_PROMPT_TOKENS = 1_000
# Writing to a provider's prompt cache costs more than ordinary input, and GPT does it unasked. For
# a model without these prices in the config: the most that any maker charges (ADR 0012).
CACHE_WRITE_FACTOR, LONG_CACHE_WRITE_FACTOR = 1.25, 2.5


class SpendingRefused(Exception):
    """The call was not made."""

    def __init__(self, status: int, message: str, *, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class Hold(Protocol):
    """Money set aside for one call to a model."""

    @property
    def payload(self) -> dict[str, Any]:
        """The request to send, which may have a limit added."""
        ...

    def settle(self, cost_usd: float) -> None: ...

    def unknown(self) -> None:
        """The call may be billed, but nobody will tell us how much."""
        ...


class Purse(Protocol):
    def hold(self, target: Target, payload: dict[str, Any]) -> Hold:
        """Raise SpendingRefused if the call could go over the cap."""
        ...


@dataclass(frozen=True)
class _FreeHold:
    payload: dict[str, Any]

    def settle(self, cost_usd: float) -> None:
        return None

    def unknown(self) -> None:
        return None


class NoCap:
    """What `switchyard serve` uses."""

    def hold(self, target: Target, payload: dict[str, Any]) -> Hold:
        return _FreeHold(payload)


def settle_failure(hold: Hold, exc: ProviderError) -> None:
    """A provider that refuses a call doesn't bill it. After a timeout or a cut connection, or a
    "200 OK" without an answer, it may."""
    if exc.sent and exc.status in (None, 200):
        hold.unknown()
    else:
        hold.settle(0.0)


@dataclass(frozen=True)
class Today:
    known_usd: float  # What answers cost.
    held_usd: float  # Set aside for answers that are being written.
    unknown_usd: float  # The highest cost of calls that were cut off.
    cap_usd: float | None

    @property
    def counted_usd(self) -> float:
        return self.known_usd + self.held_usd + self.unknown_usd


class SpendBook:
    """The amounts in one SQLite file, shared by every gateway of this user. Simulated spending is
    counted apart from real spending."""

    def __init__(
        self,
        path: Path | str,
        *,
        simulated: bool = False,
        today: Callable[[], dt.date] = dt.date.today,
    ) -> None:
        self._simulated = simulated
        self._today = today
        # Autocommit, because `_transaction` begins and ends each transaction itself.
        self._db = sqlite3.connect(path, timeout=5, isolation_level=None, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS spent (
                day TEXT, simulated INTEGER, usd REAL NOT NULL, PRIMARY KEY (day, simulated)
            );
            CREATE TABLE IF NOT EXISTS held (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                day TEXT NOT NULL, simulated INTEGER NOT NULL, usd REAL NOT NULL,
                unknown INTEGER NOT NULL DEFAULT 0
            );
            """
        )

    @contextmanager
    def _transaction(self) -> Any:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def cap(self) -> float | None:
        row = self._db.execute("SELECT value FROM settings WHERE name = 'cap_usd'").fetchone()
        if row is None:
            return DEFAULT_CAP_USD
        return None if row[0] == "off" else float(row[0])

    def set_cap(self, usd: float | None) -> None:
        if usd is not None and not (math.isfinite(usd) and usd > 0):
            raise ValueError("the cap must be more than 0")
        value = "off" if usd is None else repr(usd)
        self._db.execute("INSERT OR REPLACE INTO settings VALUES ('cap_usd', ?)", (value,))

    def today(self) -> Today:
        key = (self._today().isoformat(), self._simulated)
        known = self._db.execute(
            "SELECT coalesce(sum(usd), 0) FROM spent WHERE day = ? AND simulated = ?", key
        ).fetchone()[0]
        held, unknown = self._db.execute(
            "SELECT coalesce(sum(usd) FILTER (WHERE NOT unknown), 0),"
            " coalesce(sum(usd) FILTER (WHERE unknown), 0)"
            " FROM held WHERE day = ? AND simulated = ?",
            key,
        ).fetchone()
        return Today(known, held, unknown, self.cap())

    def hold(self, usd: float) -> int:
        with self._transaction():
            now = self.today()
            if now.cap_usd is not None and now.counted_usd + usd > now.cap_usd + 1e-9:
                raise _refusal(now, now.cap_usd, usd)
            row = self._db.execute(
                "INSERT INTO held (day, simulated, usd) VALUES (?, ?, ?)",
                (self._today().isoformat(), self._simulated, usd),
            )
            assert row.lastrowid is not None
            return row.lastrowid

    def settle(self, hold_id: int, usd: float) -> None:
        with self._transaction():
            row = self._db.execute(
                "DELETE FROM held WHERE id = ? RETURNING day, simulated", (hold_id,)
            ).fetchone()
            if row is not None:
                self._db.execute(
                    "INSERT INTO spent VALUES (?, ?, ?)"
                    " ON CONFLICT DO UPDATE SET usd = usd + excluded.usd",
                    (*row, usd),
                )

    def mark_unknown(self, hold_id: int) -> None:
        self._db.execute("UPDATE held SET unknown = 1 WHERE id = ?", (hold_id,))

    def close(self) -> None:
        self._db.close()


def _refusal(now: Today, cap: float, usd: float) -> SpendingRefused:
    raise_it = f"To raise the cap, run: switchyard cap {_suggested(cap)}"
    if now.known_usd + now.unknown_usd + usd > cap + 1e-9:
        left = max(0.0, cap - now.known_usd - now.unknown_usd)
        counted = f"{dollars(cap - left)} of today's {dollars(cap)} spending cap is used"
        if left > 0:
            counted += (
                f", and this answer could cost up to {dollars(usd)}."
                " A smaller max_tokens lowers that"
            )
        return SpendingRefused(
            402,
            f"Switchyard did not send this request. {counted}. {raise_it}"
            " (it works at once). The count starts again at midnight.",
            code="spending_cap_reached",
        )
    return SpendingRefused(
        429,
        f"Switchyard did not send this request. {dollars(now.held_usd)} of today's {dollars(cap)}"
        " spending cap is set aside for answers that are being written. Try again when they are"
        f" done. {raise_it}.",
        code="spending_cap_busy",
    )


def _suggested(cap: float) -> str:
    return f"{max(5, math.ceil(cap * 2))}"


def dollars(usd: float) -> str:
    """Cents, or more digits for amounts that would otherwise look like nothing."""
    if 0 < usd < 0.01:
        return "$" + f"{usd:.6f}".rstrip("0").rstrip(".") if usd >= 0.000001 else "under $0.000001"
    return f"${usd:.2f}"


class CappedPurse:
    def __init__(self, book: SpendBook) -> None:
        self.book = book

    def hold(self, target: Target, payload: dict[str, Any]) -> Hold:
        payload, answer_tokens = _limited(payload)
        highest = highest_cost_usd(target, payload, answer_tokens)
        try:
            return _BookedHold(payload, self.book, self.book.hold(highest))
        except sqlite3.Error as exc:
            log.error("could not write the spending record: %s", exc)
            raise SpendingRefused(
                503,
                "Switchyard did not send this request, because it could not write down what it"
                f" would cost ({exc}). Is the disk full?",
                code="spending_record_unavailable",
            ) from None


@dataclass(frozen=True)
class _BookedHold:
    payload: dict[str, Any]
    book: SpendBook
    id: int

    def settle(self, cost_usd: float) -> None:
        self._write(lambda: self.book.settle(self.id, cost_usd))

    def unknown(self) -> None:
        self._write(lambda: self.book.mark_unknown(self.id))

    @staticmethod
    def _write(change: Callable[[], None]) -> None:
        # The answer is already paid for, so it is still delivered. The hold stays counted.
        try:
            change()
        except sqlite3.Error as exc:
            log.error("could not write the spending record: %s", exc)


def highest_cost_usd(target: Target, payload: dict[str, Any], answer_tokens: int) -> float:
    prompt_tokens = prompt_ceiling(payload)
    prices = target.prices(prompt_tokens)
    write = prices.cache_write_per_mtok
    if write is None:
        write = prices.input_per_mtok * CACHE_WRITE_FACTOR
    if asks_for_long_cache(payload):
        long = prices.cache_write_long_per_mtok
        write = prices.input_per_mtok * LONG_CACHE_WRITE_FACTOR if long is None else long
    dearest = max(prices.input_per_mtok, write)
    return (prompt_tokens * dearest + answer_tokens * prices.output_per_mtok) / 1_000_000


def _limited(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """The request with a limit on the length of its answer, and that limit in tokens."""
    limits = (_count(payload.get("max_tokens")), _count(payload.get("max_completion_tokens")))
    longest = max(limits)
    if not longest:
        longest = MAX_ANSWER_TOKENS
        payload = {**payload, "max_tokens": longest}
    return payload, longest * max(1, _count(payload.get("n")))


def _count(value: Any) -> int:
    return max(0, value) if isinstance(value, int) and not isinstance(value, bool) else 0


def prompt_ceiling(payload: dict[str, Any]) -> int:
    """More tokens than the prompt will have. English has about 4 bytes per token, and other
    languages and code have 2 or more."""

    def size(value: Any) -> int:
        if isinstance(value, dict):
            if value.get("type") in ("image_url", "input_audio", "file", "video_url"):
                return ATTACHMENT_TOKENS * 2
            return sum(size(k) + size(v) for k, v in value.items())
        if isinstance(value, list):
            return sum(map(size, value))
        return len(str(value).encode(errors="replace")) + 2

    added = TOOL_PROMPT_TOKENS if payload.get("tools") or payload.get("functions") else 0
    return math.ceil(size(payload) / 2) + added
