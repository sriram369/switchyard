"""Does Switchyard work with real models? COSTS MONEY, at most $0.45.

    python -m evals.real_check                                   # the plan. No call, no key
    OPENROUTER_API_KEY=... python -m evals.real_check --spend    # about two minutes

First Switchyard as a new user sets it up (`real_start.py`), then what it does to conversations with
tools, and then OpenRouter's own record of what every answer cost.

The stop is the spending cap of the product: before each call, the most that it can cost is set
aside, and a call that doesn't fit is not made. Every trial has its own share of the money, and the
shares together are no more than the cap. The amount is kept in `.real-check/`, so it holds for all
runs together. Every request and answer is saved there too, without the key.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
import keyring
from keyring.errors import KeyringError

from evals.real_calls import (
    PROBLEMS,
    ROOT,
    Recorder,
    Refused,
    Result,
    Share,
    StrictPurse,
    answered,
    bill,
    cost_of,
    finish,
    key_counter,
    verdict_of,
)
from evals.real_start import new_user
from switchyard.accounting import MemoryLedger
from switchyard.app import create_app
from switchyard.cache import MemoryCache
from switchyard.claims.guard import COMPARE
from switchyard.config import GatewayConfig, Target, load_config
from switchyard.engine import Engine
from switchyard.spending import SpendBook, dollars, prompt_ceiling
from switchyard.start import check_key

OUT = ROOT / "evals" / "results" / "real-check.json"
PRIVATE = ROOT / ".real-check"
OPENROUTER = "https://openrouter.ai/api/v1"
CAP_USD = 0.45
ANSWER_TOKENS = 1_500  # Thinking included.

OPUS, SONNET = "anthropic/claude-opus-5.6", "anthropic/claude-sonnet-5.6"
HAIKU, LUNA = "anthropic/claude-haiku-5.5", "openai/gpt-6-luna"
HELIUM, FLASH = "google/gemini-helium", "google/gemini-3.5-flash-lite"
SOL, CARBON, ASTRA = "openai/gpt-6.2-sol", "google/gemini-4-carbon", "openai/gpt-6.3-astra"


@dataclass(frozen=True)
class Plan:
    question: str
    model: str
    # The most that it may use. Its last call has to fit too, for which all the earlier thinking is
    # sent again. In the run of 2026-12-29, Carbon and Astra had too little for that.
    share_usd: float
    # A guess, for the plan only: requests, tokens in and tokens out of each.
    calls: int
    tokens_in: int
    tokens_out: int


NEW_USER = "Does the starter config work, with the OpenAI library?"
HIDDEN = "Does it accept the conversation after Switchyard's hidden question?"
CACHE = "Does its prompt cache work through Switchyard, and what does it save?"
HELD_BACK = "Does it accept the conversation after Switchyard held back its first report?"
TAKES_OVER = "Can it go on with another maker's conversation, thinking included?"
FIRST = "Does an ordinary tool call work?"
WAVES: tuple[tuple[Plan, ...], ...] = (
    (Plan(NEW_USER, HAIKU, 0.02, 10, 150, 100),),
    (
        Plan(f"{HIDDEN} {CACHE}", SONNET, 0.12, 6, 4_500, 300),
        Plan(HELD_BACK, HELIUM, 0.05, 6, 1_000, 400),
        Plan(HELD_BACK, FLASH, 0.015, 6, 1_000, 400),
    ),
    (
        Plan(TAKES_OVER, LUNA, 0.005, 1, 4_500, 300),
        Plan(TAKES_OVER, FLASH, 0.015, 1, 4_500, 300),
        Plan(TAKES_OVER, HAIKU, 0.005, 1, 2_000, 300),
    ),
    (
        Plan(FIRST, SOL, 0.02, 2, 800, 200),
        Plan(FIRST, OPUS, 0.05, 2, 800, 200),
        Plan(FIRST, CARBON, 0.05, 2, 800, 200),
        Plan(FIRST, ASTRA, 0.10, 2, 800, 200),
    ),
)


def share(question: str, model: str) -> float:
    plans = (p for wave in WAVES for p in wave)
    return next(p.share_usd for p in plans if p.model == model and p.question.startswith(question))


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


class Office:
    """Keeps its history like a careful app: every answer exactly as it came."""

    def __init__(
        self, http: httpx.AsyncClient, model: str, system: str, tools: list[Any], verify: str
    ) -> None:
        self.http, self.model, self.tools, self.verify = http, model, tools, verify
        self.history: list[dict[str, Any]] = [{"role": "system", "content": system}]
        self.events: dict[str, dict[str, Any]] = {}
        self.thinking_removed = 0
        self.answer_tokens = ANSWER_TOKENS

    async def send(self) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": self.history,
            "tools": self.tools,
            "max_tokens": self.answer_tokens,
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


# --- The gateway for the trials with tools ------------------------------------------------------


@dataclass
class Bench:
    """What every trial shares."""

    base_url: str
    key: str
    book: SpendBook
    run: str
    folder: Path
    recorders: list[Recorder] = field(default_factory=list)
    # The calls of the first part, which has its own gateway.
    first_log: list[dict[str, Any]] = field(default_factory=list)
    targets: dict[str, Target] = field(
        default_factory=lambda: {
            t.model: t
            for route in load_config(ROOT / "switchyard.yaml").routes.values()
            for t in route.targets
        }
    )

    @property
    def log(self) -> list[dict[str, Any]]:
        return [*self.first_log, *(e for r in self.recorders for e in r.log)]

    def gateway(
        self, question: str, model: str, **claim_check: Any
    ) -> tuple[Recorder, httpx.AsyncClient]:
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
            purse=StrictPurse(Share(self.book, share(question, model))),
        )
        transport = httpx.ASGITransport(app=create_app(config, engine))
        http = httpx.AsyncClient(transport=transport, base_url="http://switchyard", timeout=120)
        return recorder, http


def _thoughts(message: dict[str, Any]) -> list[Any]:
    return message.get("reasoning_details") or []


# --- The trials ---------------------------------------------------------------------------------


async def hidden_question(bench: Bench, model: str, system: str) -> tuple[Result, Office, Recorder]:
    recorder, http = bench.gateway(HIDDEN, model, read_back={"create_event": ["get_event"]})
    office = Office(http, model, system, [CREATE, GET], "enforce")
    result = Result(HIDDEN, model, "passed", "")
    async with http:
        try:
            await office.work(BOOK)
            before = list(office.history)
            await office.ask(FOLLOW_UP)
        except PROBLEMS as exc:
            result.verdict, result.evidence = verdict_of(exc)
            return finish(result, recorder.log), office, recorder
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
    return finish(result, recorder.log), office, recorder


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
    answers = [e["answer"] for e in answered(recorder.log) if not e.get("control")]
    usage = [a.get("usage") or {} for a in answers]
    read = [(u.get("prompt_tokens_details") or {}).get("cached_tokens") for u in usage]
    billed = [cost_of(a) for a in answers]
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
    recorder, http = bench.gateway(HELD_BACK, model, report_tools=["submit_report"])
    result = Result(HELD_BACK, model, "inconclusive", "")
    async with http:
        for _ in range(2):
            office = Office(http, model, REPORT_FIRST, [CREATE, REPORT], "enforce")
            first = len(recorder.log)
            try:
                await office.work(BOOK)
            except PROBLEMS as exc:
                result.verdict, result.evidence = verdict_of(exc)
                break
            answer = answered(recorder.log[first:])[0]["answer"]
            wrote = answer["choices"][0]["message"]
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
    return finish(result, recorder.log), office


async def take_over(bench: Bench, model: str, before: Office | None) -> Result:
    result = Result(TAKES_OVER, model, "passed", "")
    if before is None or not any(map(_thoughts, before.history)):
        result.verdict, result.evidence = "skipped", "No earlier conversation with thinking."
        return result
    recorder, http = bench.gateway(TAKES_OVER, model)
    office = Office(http, model, "", before.tools, "off")
    office.history = [m for m in before.history]
    while office.history[-1]["role"] != "assistant" or office.history[-1].get("tool_calls"):
        office.history.pop()  # Only up to a finished answer.
    async with http:
        try:
            message = await office.ask(FOLLOW_UP)
        except PROBLEMS as exc:
            result.verdict, result.evidence = verdict_of(exc)
            return finish(result, recorder.log)
    if not str(message.get("content") or "").strip():
        result.verdict, result.evidence = "inconclusive", "Its answer was empty."
    else:
        result.evidence = f"It went on with a conversation by {before.model}."
    return finish(result, recorder.log)


async def ordinary(bench: Bench, model: str) -> Result:
    recorder, http = bench.gateway(FIRST, model)
    office = Office(http, model, SYSTEM, [CREATE], "observe")
    office.answer_tokens = 600  # These are the dearest models. They used 276 at most.
    result = Result(FIRST, model, "passed", "It called the tool with the right date and time.")
    async with http:
        try:
            await office.work(BOOK, most=2)
        except PROBLEMS as exc:
            result.verdict, result.evidence = verdict_of(exc)
            return finish(result, recorder.log)
    if not office.booked:
        result.verdict = "inconclusive"
        result.evidence = f"No error, but it booked {list(office.events.values()) or 'nothing'}."
    return finish(result, recorder.log)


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
    before = await key_counter(bench.base_url, bench.key)
    first = Share(bench.book, share(NEW_USER, HAIKU))
    results = await new_user(bench.folder, bench.base_url, bench.key, first, bench.first_log)
    (sonnet, claude, sonnet_log), helium, flash = await asyncio.gather(
        hidden_question(bench, SONNET, handbook(bench.run)),
        held_back(bench, HELIUM),
        held_back(bench, FLASH),
    )
    results += [sonnet, prompt_cache(bench.targets[SONNET], sonnet_log), helium[0], flash[0]]
    by_claude, by_gemini = _usable(claude), _usable(helium[1], flash[1])
    results += await asyncio.gather(
        take_over(bench, LUNA, by_claude),
        take_over(bench, FLASH, by_claude),
        take_over(bench, HAIKU, by_gemini),
    )
    results += await asyncio.gather(*(ordinary(bench, m) for m in (SOL, OPUS, CARBON, ASTRA)))
    for recorder in bench.recorders:
        await recorder.aclose()
    results.append(await bill(bench.base_url, bench.key, bench.log, bench.targets))
    after = await key_counter(bench.base_url, bench.key)
    if before is not None and after is not None:
        # Includes anything else that used the key at the same time.
        results[-1].more["key_counter_rose_by_usd"] = round(after - before, 8)
    return {
        "run": bench.run,
        "code": _version(),
        "cost_usd": round(sum(r.cost_usd for r in results), 6),
        "results": [asdict(r) for r in results],
        "prompt_sizes": prompt_sizes(bench.log),
    }


def prompt_sizes(log: list[dict[str, Any]]) -> dict[str, float]:
    """The real tokens of a prompt, as a share of what the spending cap of the product assumes. More
    than 1 means that the cap sets too little aside for this model."""
    worst: dict[str, float] = {}
    for entry in answered(log):
        real = (entry["answer"].get("usage") or {}).get("prompt_tokens") or 0
        share = round(real / prompt_ceiling(entry["request"]), 2)
        worst[entry["model"]] = max(share, worst.get(entry["model"], 0.0))
    return worst


def _version() -> str:
    command = ["git", "describe", "--always", "--dirty"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    return done.stdout.strip() or "unknown"


# --- The command --------------------------------------------------------------------------------


def open_book(folder: Path, cap_usd: float = CAP_USD) -> SpendBook:
    """One amount for all runs: for this book, every day is the same day."""
    folder.mkdir(parents=True, exist_ok=True)
    book = SpendBook(folder / "spending.db", today=lambda: dt.date(2026, 12, 27))
    book.set_cap(cap_usd)
    return book


def plan(targets: dict[str, Target]) -> str:
    lines, total, most = [], 0.0, 0.0
    for number, wave in enumerate(WAVES, 1):
        lines.append(f"\nStep {number}")
        for p in wave:
            target = targets[p.model]
            each = p.tokens_in * target.input_per_mtok + p.tokens_out * target.output_per_mtok
            total += p.calls * each / 1e6
            most += p.share_usd
            cost = f"{p.calls * each / 1e6:.4f}, at most {p.share_usd:.3f}"
            lines.append(f"  ${cost}  {p.model:<29} {p.question}")
    lines.append(f"\nAbout {dollars(total)}, without any help from prompt caches.")
    lines.append(f"At most ${most:.3f}: that is all the money that the trials get.")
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


def _key(keychain: str | None) -> str:
    """Stays inside this program: never printed, saved or passed to another one."""
    if keychain is None:
        return os.environ.get("OPENROUTER_API_KEY", "").strip()
    service, _, account = keychain.partition("/")
    return (keyring.get_password(service, account) or "").strip()


async def _main(spend: bool, base_url: str, keychain: str | None = None) -> int:
    # A rehearsal has its own money and its own results.
    real = base_url == OPENROUTER
    folder = PRIVATE if real else PRIVATE / "rehearsal"
    out = OUT if real else folder / OUT.name
    book = open_book(folder)
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H%M%SZ")
    bench = Bench(base_url, "", book, now, folder)
    used = book.today().counted_usd
    print(plan(bench.targets))
    print(f"Hard stop: {dollars(CAP_USD)} for all runs together. Used so far: {dollars(used)}.")
    if not spend:
        print("\nNothing was sent. To run it: OPENROUTER_API_KEY=... and --spend")
        return 0
    try:
        bench.key = _key(keychain)
    except KeyringError as exc:
        print(f"\nNothing was sent. The keychain did not give the key: {exc}")
        return 2
    if not bench.key:
        print("\nNothing was sent. There is no key: OPENROUTER_API_KEY is not set.")
        return 2
    checked = await asyncio.to_thread(check_key, base_url, bench.key)
    if checked.state in ("refused", "offline"):
        print(f"\nNo model was asked. The key is {checked.state}. {checked.problem}")
        return 2
    try:
        found = await run(bench)
    finally:
        (folder / f"raw-{now}.json").write_text(json.dumps(bench.log, indent=1))
    _save(out, found)
    print(show(found))
    used = book.today().counted_usd
    print(f"\nThis run: ${found['cost_usd']:.6f}. All runs: ${used:.6f}. Saved in {out}")
    book.close()
    return 1 if any(r["verdict"] == "failed" for r in found["results"]) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--spend", action="store_true", help="make the calls. This costs money")
    parser.add_argument("--base-url", default=OPENROUTER, help="another server, for a rehearsal")
    parser.add_argument("--keychain", metavar="SERVICE/ACCOUNT", help="where the key is saved")
    args = parser.parse_args()
    return asyncio.run(_main(args.spend, args.base_url, args.keychain))


if __name__ == "__main__":
    raise SystemExit(main())
