"""What the parts of the paid check share: the record of every call, the money, and the results."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import openai

from switchyard.accounting import request_cost_usd
from switchyard.chunks import Assembler
from switchyard.config import Target
from switchyard.providers.base import ChatResult, ProviderError, usage_from_body
from switchyard.providers.openai_compat import OpenAICompatProvider
from switchyard.spending import CappedPurse, Hold, SpendBook, dollars

ROOT = Path(__file__).resolve().parents[1]
BILL = "Does the cost that Switchyard counted match what OpenRouter billed?"


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


# One odd answer must not lose the results of the other calls, which are paid for.
PROBLEMS = (
    *(Refused, KeyError, IndexError, TypeError, ValueError, AttributeError),
    *(httpx.HTTPError, openai.OpenAIError),
)


# --- The record ---------------------------------------------------------------------------------


class Recorder(OpenAICompatProvider):
    """Remembers every request and what came back. The app sees only the last answer."""

    def __init__(self, base_url: str, key: str) -> None:
        super().__init__("openrouter", base_url=base_url, api_key=key)
        self.log: list[dict[str, Any]] = []

    def _entry(self, payload: dict[str, Any], model: str) -> dict[str, Any]:
        entry: dict[str, Any] = {"model": model, "request": payload, "status": None}
        self.log.append(entry)
        return entry

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        entry = self._entry(payload, model)
        try:
            result = await super().chat(payload, model=model, timeout_s=timeout_s)
        except ProviderError as exc:
            entry |= {"status": exc.status, "error": str(exc)}
            raise
        entry |= {"status": 200, "answer": result.body}
        return result

    async def stream(
        self, payload: dict[str, Any], *, model: str
    ) -> AsyncGenerator[dict[str, Any]]:
        entry, whole = self._entry(payload, model), Assembler()
        try:
            async for chunk in super().stream(payload, model=model):
                whole.add(chunk)
                yield chunk
        except ProviderError as exc:
            entry |= {"status": exc.status, "error": str(exc)}
            raise
        finally:
            if whole.finished:
                entry |= {"status": 200, "answer": whole.body()}

    def messages(self) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
        """Each request that was answered, and the message as the model wrote it."""
        for entry in answered(self.log):
            yield entry["request"], entry["answer"]["choices"][0]["message"]


def answered(log: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in log if e["status"] == 200 and "answer" in e]


def cost_of(answer: dict[str, Any]) -> float | None:
    cost = (answer.get("usage") or {}).get("cost")
    return float(cost) if isinstance(cost, int | float) else None


# --- The money ----------------------------------------------------------------------------------


class Share(SpendBook):
    """The part of the money that one trial may use. Every amount also counts in the whole book, so
    a trial that goes wrong can use up neither the money of the others nor more than the whole."""

    def __init__(self, whole: SpendBook, usd: float) -> None:
        super().__init__(":memory:", today=whole._today)
        self.set_cap(usd)
        self._whole = whole
        self._same: dict[int, int] = {}

    def hold(self, usd: float) -> int:
        mine = super().hold(usd)
        try:
            self._same[mine] = self._whole.hold(usd)
        except BaseException:
            super().settle(mine, 0.0)
            raise
        return mine

    def settle(self, hold_id: int, usd: float) -> None:
        super().settle(hold_id, usd)
        self._whole.settle(self._same[hold_id], usd)

    def mark_unknown(self, hold_id: int) -> None:
        super().mark_unknown(hold_id)
        self._whole.mark_unknown(self._same[hold_id])


class StrictPurse(CappedPurse):
    """Sets aside one token for every byte of the prompt, the most that a tokenizer can make of it.
    The product assumes half of that. `prompt_sizes` in the result says if that is enough."""

    def hold(self, target: Target, payload: dict[str, Any]) -> Hold:
        write = target.cache_write_per_mtok or target.input_per_mtok * 1.25
        double = {
            "input_per_mtok": target.input_per_mtok * 2,
            "cache_write_per_mtok": write * 2,
        }
        return super().hold(target.model_copy(update=double), payload)


# --- Results ------------------------------------------------------------------------------------


@dataclass
class Result:
    question: str
    model: str
    # passed, failed, inconclusive (it didn't come to the case that we wanted to see), or skipped
    # (the money was used up).
    verdict: str
    evidence: str
    requests: int = 0
    cost_usd: float = 0.0
    more: dict[str, Any] = field(default_factory=dict)


def verdict_of(exc: Exception) -> tuple[str, str]:
    if not isinstance(exc, Refused):
        return "inconclusive", f"An answer that this check can't read: {type(exc).__name__}: {exc}"
    if exc.code.startswith("spending_cap"):
        return "skipped", "There was no room left under the cap."
    if exc.status == 400:
        return "failed", f"Refused with 400: {exc}"
    return "inconclusive", f"HTTP {exc.status}: {exc}"


def finish(result: Result, log: list[dict[str, Any]]) -> Result:
    result.requests = len(log)
    result.cost_usd = round(sum(cost_of(e["answer"]) or 0 for e in answered(log)), 6)
    # Switchyard hides it if a model refuses the hidden question: it then sends the app's own
    # request. The app is fine, but it is a failure that this check has to show.
    refused = [e for e in log if e["status"] == 400 and not e.get("control")]
    if refused and result.verdict != "failed":
        result.verdict = "failed"
        result.evidence = f"A request was refused with 400: {refused[0]['error']}"
    return result


# --- The bill -----------------------------------------------------------------------------------


async def key_counter(base_url: str, key: str) -> float | None:
    """What this key has spent in all, as OpenRouter counts it. Free."""
    try:
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"}) as http:
            answer = await http.get(f"{base_url}/key", timeout=15)
        return float(answer.json()["data"]["usage"])
    except PROBLEMS:
        return None


async def bill(
    base_url: str,
    key: str,
    log: list[dict[str, Any]],
    targets: dict[str, Target],
    *,
    rounds: int = 12,
    pause_s: float = 3.0,
) -> Result:
    """Ask OpenRouter for its record of every answer. This is free. A record can take a while."""
    calls = answered(log)
    counted = {e["answer"]["id"]: cost_of(e["answer"]) for e in calls}
    billed: dict[str, float] = {}
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=15) as http:

        async def look_up(number: str) -> None:
            try:
                found = await http.get(f"{base_url}/generation", params={"id": number})
                if found.status_code == 200:
                    billed[number] = float(found.json()["data"]["total_cost"])
            except PROBLEMS:
                pass  # Asked again in the next round.

        for turn in range(rounds):
            missing = [number for number in counted if number not in billed]
            if not missing:
                break
            if turn:
                await asyncio.sleep(pause_s)
            await asyncio.gather(*map(look_up, missing))

    pairs = [(counted[n] or 0.0, billed[n]) for n in billed]
    by_model: dict[str, dict[str, float]] = {}
    for entry in calls:
        target, usage = targets[entry["model"]], usage_from_body(entry["answer"])
        sums = by_model.setdefault(entry["model"], {"reported_usd": 0.0, "our_prices_usd": 0.0})
        sums["reported_usd"] += cost_of(entry["answer"]) or 0.0
        sums["our_prices_usd"] += request_cost_usd(target, usage, {})[0]
    ours, theirs = sum(a for a, _ in pairs), sum(b for _, b in pairs)
    result = Result(BILL, "all", "passed", "")
    result.more = {
        "answers": len(counted),
        "found_at_openrouter": len(billed),
        "switchyard_usd": round(ours, 8),
        "openrouter_usd": round(theirs, 8),
        "largest_difference_usd": round(max((abs(a - b) for a, b in pairs), default=0.0), 8),
        "by_model": {m: {k: round(v, 8) for k, v in s.items()} for m, s in by_model.items()},
    }
    result.evidence = (
        f"{len(billed)} of {len(counted)} answers found there. Switchyard counted {dollars(ours)}"
        f" for them, OpenRouter {dollars(theirs)}."
    )
    if result.more["largest_difference_usd"] > 1e-6:
        result.verdict = "failed"
    elif not counted or len(billed) < len(counted):
        result.verdict = "inconclusive"
    return result
