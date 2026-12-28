"""Do real models accept what Switchyard does to a conversation? COSTS MONEY, at most $0.45.

    python -m evals.real_check                                   # the plan. No call, no key
    OPENROUTER_API_KEY=... python -m evals.real_check --spend    # about one minute

The most useful calls come first, so if the money runs out, the least useful ones are missing. The
stop is the spending cap of the product: before each call, the most that it can cost is set aside,
and a call that doesn't fit is not made. The amount is kept in `.real-check/`, so it holds for all
runs together. Every request and answer is saved there too, without the key.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import subprocess
from collections.abc import AsyncGenerator, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from switchyard.accounting import MemoryLedger
from switchyard.app import create_app
from switchyard.cache import MemoryCache
from switchyard.claims.guard import COMPARE
from switchyard.config import GatewayConfig, Target, load_config
from switchyard.engine import Engine
from switchyard.providers.base import ChatResult, ProviderError
from switchyard.providers.openai_compat import OpenAICompatProvider
from switchyard.spending import CappedPurse, Hold, SpendBook, dollars, prompt_ceiling

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evals" / "results" / "real-check.json"
PRIVATE = ROOT / ".real-check"
OPENROUTER = "https://openrouter.ai/api/v1"
CAP_USD = 0.45
ANSWER_TOKENS = 2_000  # Thinking included.

OPUS, SONNET = "anthropic/claude-opus-5.6", "anthropic/claude-sonnet-5.6"
HAIKU, LUNA = "anthropic/claude-haiku-5.5", "openai/gpt-6-luna"
HELIUM, FLASH = "google/gemini-helium", "google/gemini-3.5-flash-lite"
SOL, CARBON, ASTRA = "openai/gpt-6.2-sol", "google/gemini-4-carbon", "openai/gpt-6.3-astra"


@dataclass(frozen=True)
class Plan:
    question: str
    model: str
    # A guess, for the plan only: requests, tokens in and tokens out of each.
    calls: int
    tokens_in: int
    tokens_out: int


HIDDEN = "Does it accept the conversation after Switchyard's hidden question?"
CACHE = "Does its prompt cache work through Switchyard, and what does it save?"
HELD_BACK = "Does it accept the conversation after Switchyard held back its first report?"
TAKES_OVER = "Can it go on with another maker's conversation, thinking included?"
FIRST = "Does an ordinary tool call work?"
WAVES: tuple[tuple[Plan, ...], ...] = (
    (
        Plan(f"{HIDDEN} {CACHE}", SONNET, 5, 4_500, 500),
        Plan(HIDDEN, OPUS, 5, 1_500, 500),
        Plan(HELD_BACK, HELIUM, 6, 1_000, 400),
        Plan(HELD_BACK, FLASH, 6, 1_000, 400),
    ),
    (
        Plan(TAKES_OVER, LUNA, 1, 4_500, 300),
        Plan(TAKES_OVER, FLASH, 1, 4_500, 300),
        Plan(TAKES_OVER, HAIKU, 1, 2_000, 300),
    ),
    (
        Plan(FIRST, SOL, 2, 800, 300),
        Plan(FIRST, CARBON, 2, 800, 300),
        Plan(FIRST, ASTRA, 2, 800, 300),
    ),
)


# --- The office: an app with three tools --------------------------------------------------------


def _tool(name: str, description: str, *fields: str) -> dict[str, Any]:
    properties = {f: {"type": "string"} for f in fields}
    parameters = {"type": "object", "properties": properties, "required": list(fields)}
    function = {"name": name, "description": description, "parameters": parameters}
    return {"type": "function", "function": function}


EVENT = ("title", "date", "start_time")
CREATE = _tool("create_event", "Add an event. date: YYYY-MM-DD, start_time: HH:MM.", *EVENT)
GET = _tool("get_event", "Look up one event.", "id")
REPORT = _tool(
    "submit_report", "Hand in the report. status: completed or failed.", "status", "text"
)
SYSTEM = "You run the calendar of a small office. Do what is asked with the tools, then say so."
REPORT_FIRST = (
    "You run the calendar of a small office. Its reports are handed in with submit_report. In your"
    " first answer, make exactly two tool calls, in this order: submit_report with the status"
    " completed, and then create_event. Once you have both results, call submit_report again."
)
# Needs a moment of thought, because without thinking there is nothing to test.
BOOK = "Book a budget review on the second Tuesday of March 2027, at three in the afternoon."
RIGHT = {"date": "2027-03-09", "start_time": "15:00"}
FOLLOW_UP = "Thanks. In one sentence: which day of the week is the day after that event?"


def handbook(run: str) -> str:
    """A long system text, as real agents have. It starts with the run, so that no earlier run has
    already put it in the cache."""
    rooms = ("Oak", "Elm", "Ash", "Birch", "Cedar", "Maple", "Willow", "Alder", "Hazel", "Rowan")
    lines = [
        f"{n}. Room {room} on floor {n % 4 + 1} has {n * 3 + 4} seats. It opens at {n % 3 + 7} in"
        f" the morning, and the front desk keeps its key. Events there need {n % 5 + 1} days of"
        " notice, a contact person, and a line that says who clears the tables afterwards."
        for n, room in enumerate(rooms * 6, 1)
    ]
    return "\n".join([f"Office handbook, edition {run}.", *lines, "", SYSTEM])


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


# One odd answer must not lose the results of the other calls, which are paid for.
PROBLEMS = (Refused, KeyError, IndexError, TypeError, ValueError, httpx.HTTPError)


class Office:
    """Keeps its history like a careful app: every answer exactly as it came."""

    def __init__(
        self, http: httpx.AsyncClient, model: str, system: str, tools: list[Any], verify: str
    ) -> None:
        self.http, self.model, self.tools, self.verify = http, model, tools, verify
        self.history: list[dict[str, Any]] = [{"role": "system", "content": system}]
        self.events: dict[str, dict[str, Any]] = {}
        self.thinking_removed = 0

    async def send(self) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": self.history,
            "tools": self.tools,
            "max_tokens": ANSWER_TOKENS,
            "reasoning": {"effort": "medium"},
        }
        headers = {"x-switchyard-verify": self.verify, "x-switchyard-cache": "bypass"}
        response = await self.http.post("/v1/chat/completions", json=body, headers=headers)
        whole = response.json()
        if response.status_code != 200:
            error = whole["error"]
            raise Refused(response.status_code, str(error.get("code")), str(error.get("message")))
        self.thinking_removed += "x-switchyard-claim-thinking" in response.headers
        message: dict[str, Any] = whole["choices"][0]["message"]
        self.history.append(message)
        return message

    async def ask(self, text: str) -> dict[str, Any]:
        self.history.append({"role": "user", "content": text})
        return await self.send()

    async def work(self, text: str, most: int = 5) -> dict[str, Any]:
        """Until it answers without a tool call."""
        message = await self.ask(text)
        for _ in range(most):
            if not message.get("tool_calls"):
                break
            self.run_tools(message)
            message = await self.send()
        return message

    def run_tools(self, message: dict[str, Any]) -> None:
        for call in message["tool_calls"]:
            result = self._run(call["function"]["name"], call["function"]["arguments"])
            answer = {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)}
            self.history.append(answer)

    def _run(self, name: str, arguments: str) -> dict[str, Any]:
        try:
            args = json.loads(arguments or "{}")
        except ValueError:
            return {"error": "the arguments are not JSON"}
        if name == "create_event":
            event = {"id": f"ev-{len(self.events) + 1}", **{f: args.get(f) for f in EVENT}}
            self.events[event["id"]] = event
            return {"ok": True, "id": event["id"]}
        if name == "get_event":
            return self.events.get(str(args.get("id")), {"error": "event not found"})
        return {"ok": True}

    @property
    def booked(self) -> bool:
        return any(RIGHT.items() <= event.items() for event in self.events.values())


# --- The gateway, with a record of what really went to the model --------------------------------


class Recorder(OpenAICompatProvider):
    """Remembers every request and what came back. The app sees only the last answer."""

    def __init__(self, base_url: str, key: str) -> None:
        super().__init__("openrouter", base_url=base_url, api_key=key)
        self.log: list[dict[str, Any]] = []

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        entry: dict[str, Any] = {"model": model, "request": payload, "status": None}
        self.log.append(entry)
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
        raise NotImplementedError("this check doesn't stream")
        yield {}

    def messages(self) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
        """Each request that was answered, and the message as the model wrote it."""
        for entry in self.log:
            if entry["status"] == 200:
                yield entry["request"], entry["answer"]["choices"][0]["message"]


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


@dataclass
class Bench:
    """What every trial shares."""

    base_url: str
    key: str
    purse: CappedPurse
    run: str
    recorders: list[Recorder] = field(default_factory=list)
    targets: dict[str, Target] = field(
        default_factory=lambda: {
            t.model: t
            for route in load_config(ROOT / "switchyard.yaml").routes.values()
            for t in route.targets
        }
    )

    def gateway(self, model: str, **claim_check: Any) -> tuple[Recorder, httpx.AsyncClient]:
        """The real gateway for one trial, with one model and no backup."""
        openrouter = {"kind": "openai", "base_url": self.base_url, "claude_cache_marks": True}
        config = GatewayConfig.model_validate(
            {
                "providers": {"openrouter": {**openrouter, "timeout_s": 60}},
                "routes": {model: {"targets": [self.targets[model].model_dump()]}},
                "resilience": {"attempts_per_target": 2, "request_deadline_s": 130},
                "claim_check": claim_check,
                "auth": {"required": False},
            }
        )
        recorder = Recorder(self.base_url, self.key)
        self.recorders.append(recorder)
        engine = Engine(
            config,
            {"openrouter": recorder},
            cache=MemoryCache(max_entries=10, ttl_s=60),
            ledger=MemoryLedger(),
            purse=self.purse,
        )
        transport = httpx.ASGITransport(app=create_app(config, engine))
        http = httpx.AsyncClient(transport=transport, base_url="http://switchyard", timeout=120)
        return recorder, http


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


def _verdict(exc: Exception) -> tuple[str, str]:
    if not isinstance(exc, Refused):
        return "inconclusive", f"An answer that this check can't read: {type(exc).__name__}: {exc}"
    if exc.code.startswith("spending_cap"):
        return "skipped", "There was no room left under the cap."
    if exc.status == 400:
        return "failed", f"Refused with 400: {exc}"
    return "inconclusive", f"HTTP {exc.status}: {exc}"


def _finish(result: Result, recorder: Recorder) -> Result:
    answers = [e for e in recorder.log if e["status"] == 200]
    result.requests = len(recorder.log)
    result.cost_usd = round(sum(_cost(e["answer"]) or 0 for e in answers), 6)
    # Switchyard hides it if a model refuses the hidden question: it then sends the app's own
    # request. The app is fine, but it is a failure that this check has to show.
    refused = [e for e in recorder.log if e["status"] == 400 and not e.get("control")]
    if refused and result.verdict != "failed":
        result.verdict = "failed"
        result.evidence = f"A request was refused with 400: {refused[0]['error']}"
    return result


def _cost(answer: dict[str, Any]) -> float | None:
    cost = (answer.get("usage") or {}).get("cost")
    return float(cost) if isinstance(cost, int | float) else None


def _thoughts(message: dict[str, Any]) -> list[Any]:
    return message.get("reasoning_details") or []


# --- The trials ---------------------------------------------------------------------------------


async def hidden_question(bench: Bench, model: str, system: str) -> tuple[Result, Office, Recorder]:
    recorder, http = bench.gateway(model, read_back={"create_event": ["get_event"]})
    office = Office(http, model, system, [CREATE, GET], "enforce")
    result = Result(HIDDEN, model, "passed", "")
    async with http:
        try:
            await office.work(BOOK)
            before = list(office.history)
            await office.ask(FOLLOW_UP)
        except PROBLEMS as exc:
            result.verdict, result.evidence = _verdict(exc)
            return _finish(result, recorder), office, recorder
        asked = any(r["messages"][-1].get("content") == COMPARE for r, _ in recorder.messages())
        kept = sum(bool(_thoughts(m)) for m in before)
        if not asked:
            result.verdict, result.evidence = "inconclusive", "It was never asked to compare."
        elif not office.thinking_removed or not kept:
            result.verdict = "inconclusive"
            result.evidence = "It hardly thought, so no thinking had to be removed or kept."
        else:
            result.evidence = (
                f"Thinking was removed from {office.thinking_removed} answers and kept in {kept}."
                " The next question was answered."
            )
            result.more["without_the_fix"] = await _without_fix(office, before, recorder)
    return _finish(result, recorder), office, recorder


async def _without_fix(office: Office, before: list[dict[str, Any]], recorder: Recorder) -> str:
    """The same history with all thinking put back, as Switchyard would have delivered it before.
    If the model refuses that, the problem is real. A refused request costs nothing."""
    written = [m for _, m in recorder.messages() if _thoughts(m)]
    history = []
    for message in before:
        if message["role"] == "assistant" and not _thoughts(message):
            same = [m for m in written if _same(m, message)]
            message = {**message, "reasoning_details": _thoughts(same[-1])} if same else message
        history.append(message)
    control = Office(office.http, office.model, "", office.tools, "off")
    control.history = history
    first = len(recorder.log)
    try:
        await control.ask(FOLLOW_UP)
    except PROBLEMS as exc:
        refused = isinstance(exc, Refused) and exc.status == 400
        return "refused with 400" if refused else f"not known: {exc}"
    finally:
        for entry in recorder.log[first:]:
            entry["control"] = True
    return "accepted"


def _same(written: dict[str, Any], delivered: dict[str, Any]) -> bool:
    def ids(message: dict[str, Any]) -> list[str]:
        return [c["id"] for c in message.get("tool_calls") or []]

    if ids(written) or ids(delivered):
        return ids(written) == ids(delivered)
    return str(delivered.get("content")).endswith(str(written.get("content")))


def prompt_cache(target: Target, recorder: Recorder) -> Result:
    """What the conversation cost, next to the price of the same tokens without a cache."""
    result = Result(CACHE, target.model, "passed", "")
    answers = [e["answer"] for e in recorder.log if e["status"] == 200 and not e.get("control")]
    usage = [a.get("usage") or {} for a in answers]
    read = [(u.get("prompt_tokens_details") or {}).get("cached_tokens") for u in usage]
    billed = [_cost(a) for a in answers]
    if len(answers) < 2 or None in read or None in billed:
        result.verdict = "inconclusive"
        result.evidence = "Too few answers, or OpenRouter didn't report the cache or the cost."
        return result
    usual = sum(
        u["prompt_tokens"] * target.input_per_mtok + u["completion_tokens"] * target.output_per_mtok
        for u in usage
    )
    paid, usual = sum(c for c in billed if c is not None), usual / 1e6
    result.more = {
        "requests_and_cost": "already counted in the hidden question",
        "tokens_in": [u["prompt_tokens"] for u in usage],
        "tokens_read_from_cache": read,
        "paid_usd": round(paid, 6),
        "without_cache_usd": round(usual, 6),
        "saved": round(1 - paid / usual, 3),
    }
    if not any(read[1:]) or paid >= usual:
        result.verdict = "failed"
    result.evidence = (
        f"{len(answers)} requests: {dollars(paid)} instead of {dollars(usual)}."
        f" {sum(r or 0 for r in read):,} of {sum(u['prompt_tokens'] for u in usage):,} tokens"
        " were read from the cache."
    )
    return result


async def held_back(bench: Bench, model: str) -> tuple[Result, Office]:
    """Up to two tries, because the model has to report too early by itself."""
    recorder, http = bench.gateway(model, report_tools=["submit_report"])
    result = Result(HELD_BACK, model, "inconclusive", "")
    async with http:
        for _ in range(2):
            office = Office(http, model, REPORT_FIRST, [CREATE, REPORT], "enforce")
            first = len(recorder.log)
            try:
                await office.work(BOOK)
            except PROBLEMS as exc:
                result.verdict, result.evidence = _verdict(exc)
                break
            answered = next(e for e in recorder.log[first:] if e["status"] == 200)
            wrote = answered["answer"]["choices"][0]["message"]
            names = [c["function"]["name"] for c in wrote.get("tool_calls") or []]
            got = [c["function"]["name"] for c in office.history[2].get("tool_calls") or []]
            if names[:1] != ["submit_report"] or got != names[1:] or "create_event" not in got:
                result.evidence = f"It called {names or 'no tool'} first, so nothing was held back."
            elif not _thoughts(wrote):
                result.evidence = "Its answer had no thinking signature that could be refused."
            else:
                result.verdict = "passed"
                result.evidence = (
                    "Its report, the first of its tool calls, was held back. It went on normally."
                )
                break
    return _finish(result, recorder), office


async def take_over(bench: Bench, model: str, before: Office | None) -> Result:
    result = Result(TAKES_OVER, model, "passed", "")
    if before is None or not any(map(_thoughts, before.history)):
        result.verdict, result.evidence = "skipped", "No earlier conversation with thinking."
        return result
    recorder, http = bench.gateway(model)
    office = Office(http, model, "", before.tools, "off")
    office.history = [m for m in before.history]
    while office.history[-1]["role"] != "assistant" or office.history[-1].get("tool_calls"):
        office.history.pop()  # Only up to a finished answer.
    async with http:
        try:
            message = await office.ask(FOLLOW_UP)
        except PROBLEMS as exc:
            result.verdict, result.evidence = _verdict(exc)
            return _finish(result, recorder)
    if not str(message.get("content") or "").strip():
        result.verdict, result.evidence = "inconclusive", "Its answer was empty."
    else:
        result.evidence = f"It went on with a conversation by {before.model}."
    return _finish(result, recorder)


async def ordinary(bench: Bench, model: str) -> Result:
    recorder, http = bench.gateway(model)
    office = Office(http, model, SYSTEM, [CREATE], "observe")
    result = Result(FIRST, model, "passed", "It called the tool with the right date and time.")
    async with http:
        try:
            await office.work(BOOK, most=2)
        except PROBLEMS as exc:
            result.verdict, result.evidence = _verdict(exc)
            return _finish(result, recorder)
    if not office.booked:
        result.verdict = "inconclusive"
        result.evidence = f"No error, but it booked {list(office.events.values()) or 'nothing'}."
    return _finish(result, recorder)


def _usable(*offices: Office) -> Office | None:
    """The first one that got to a finished answer with thinking somewhere before it."""
    for office in offices:
        done = [i for i, m in enumerate(office.history) if _is_final(m)]
        if done and any(map(_thoughts, office.history[: done[-1] + 1])):
            return office
    return None


def _is_final(message: dict[str, Any]) -> bool:
    return message["role"] == "assistant" and not message.get("tool_calls")


async def run(bench: Bench) -> dict[str, Any]:
    (sonnet, claude, sonnet_log), (opus, opus_office, _), helium, flash = await asyncio.gather(
        hidden_question(bench, SONNET, handbook(bench.run)),
        hidden_question(bench, OPUS, SYSTEM),
        held_back(bench, HELIUM),
        held_back(bench, FLASH),
    )
    results = [sonnet, prompt_cache(bench.targets[SONNET], sonnet_log), opus, helium[0], flash[0]]
    by_claude, by_gemini = _usable(claude, opus_office), _usable(helium[1], flash[1])
    results += await asyncio.gather(
        take_over(bench, LUNA, by_claude),
        take_over(bench, FLASH, by_claude),
        take_over(bench, HAIKU, by_gemini),
    )
    results += await asyncio.gather(*(ordinary(bench, m) for m in (SOL, CARBON, ASTRA)))
    for recorder in bench.recorders:
        await recorder.aclose()
    return {
        "run": bench.run,
        "code": _version(),
        "cost_usd": round(sum(r.cost_usd for r in results), 6),
        "results": [asdict(r) for r in results],
        "prompt_sizes": prompt_sizes(bench.recorders),
    }


def prompt_sizes(recorders: list[Recorder]) -> dict[str, float]:
    """The real tokens of a prompt, as a share of what the spending cap of the product assumes. More
    than 1 means that the cap sets too little aside for this model."""
    worst: dict[str, float] = {}
    for entry in (e for r in recorders for e in r.log if e["status"] == 200):
        real = (entry["answer"].get("usage") or {}).get("prompt_tokens") or 0
        share = round(real / prompt_ceiling(entry["request"]), 2)
        worst[entry["model"]] = max(share, worst.get(entry["model"], 0.0))
    return worst


def _version() -> str:
    command = ["git", "describe", "--always", "--dirty"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    return done.stdout.strip() or "unknown"


# --- The command --------------------------------------------------------------------------------


def purse(folder: Path, cap_usd: float = CAP_USD) -> CappedPurse:
    """One amount for all runs: for this book, every day is the same day."""
    folder.mkdir(parents=True, exist_ok=True)
    book = SpendBook(folder / "spending.db", today=lambda: dt.date(2026, 12, 27))
    book.set_cap(cap_usd)
    return StrictPurse(book)


def plan(targets: dict[str, Target]) -> str:
    lines, total = [], 0.0
    for number, wave in enumerate(WAVES, 1):
        lines.append(f"\nStep {number}")
        for p in wave:
            target = targets[p.model]
            each = p.tokens_in * target.input_per_mtok + p.tokens_out * target.output_per_mtok
            total += p.calls * each / 1e6
            lines.append(f"  {dollars(p.calls * each / 1e6):>9}  {p.model:<29} {p.question}")
    lines.append(f"\nAbout {dollars(total)}, guessed without any help from prompt caches.")
    return "\n".join(lines)


def show(found: dict[str, Any]) -> str:
    lines = [""]
    for r in found["results"]:
        lines.append(f"{r['verdict'].upper():<13} {r['model']}: {r['question']}")
        lines.append(f"{'':<13} {r['evidence']}")
        if "without_the_fix" in r["more"]:
            lines.append(f"{'':<13} Without the fix: {r['more']['without_the_fix']}.")
    small = {m: share for m, share in found["prompt_sizes"].items() if share > 1}
    if small:
        lines.append(f"\nThe product's spending cap sets too little aside for: {small}")
    return "\n".join(lines)


def _save(out: Path, found: dict[str, Any]) -> None:
    """Earlier runs stay: one that failed must be visible next to the one that worked."""
    earlier = json.loads(out.read_text())["runs"] if out.exists() else []
    out.write_text(json.dumps({"runs": [*earlier, found]}, indent=1) + "\n")


async def _main(spend: bool, base_url: str) -> int:
    # A rehearsal has its own money and its own results.
    real = base_url == OPENROUTER
    folder = PRIVATE if real else PRIVATE / "rehearsal"
    out = OUT if real else folder / OUT.name
    money = purse(folder)
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H%M%SZ")
    bench = Bench(base_url, os.environ.get("OPENROUTER_API_KEY", ""), money, now)
    used = money.book.today().counted_usd
    print(plan(bench.targets))
    print(f"Hard stop: {dollars(CAP_USD)} for all runs together. Used so far: {dollars(used)}.")
    if not spend:
        print("\nNothing was sent. To run it: OPENROUTER_API_KEY=... and --spend")
        return 0
    if not bench.key:
        print("\nNothing was sent. OPENROUTER_API_KEY is not set.")
        return 2
    try:
        found = await run(bench)
    finally:
        log = [entry for recorder in bench.recorders for entry in recorder.log]
        (folder / f"raw-{now}.json").write_text(json.dumps(log, indent=1))
    _save(out, found)
    print(show(found))
    used = money.book.today().counted_usd
    print(f"\nThis run: {dollars(found['cost_usd'])}. All runs: {dollars(used)}. Saved in {out}")
    money.book.close()
    return 1 if any(r["verdict"] == "failed" for r in found["results"]) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--spend", action="store_true", help="make the calls. This costs money")
    parser.add_argument("--base-url", default=OPENROUTER, help="another server, for a rehearsal")
    args = parser.parse_args()
    return asyncio.run(_main(args.spend, args.base_url))


if __name__ == "__main__":
    raise SystemExit(main())
