"""The first part of the paid check: Switchyard as a new user sets it up.

`switchyard init` writes the starter config, `switchyard start` builds the gateway from it and
listens on a port of this computer, and the app uses the OpenAI library. One thing is added to the
config: a route whose first model is always broken, because a real one can't be broken on demand.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import openai
import uvicorn
import yaml

from evals.real_calls import (
    PROBLEMS,
    Recorder,
    Refused,
    Result,
    StrictPurse,
    answered,
    cost_of,
    finish,
    verdict_of,
)
from switchyard import cli, start
from switchyard.claims.guard import NOTICE
from switchyard.spending import SpendBook, dollars

ANSWER = "Does it answer, and say which model answered and what that cost?"
STREAM = "Does an answer arrive piece by piece?"
REPEAT = "Does the same question again come from the cache, for free?"
BACKUP = "Does the next model answer when the first one is broken?"
OBSERVE = "Does the claim check label a false report in `observe`, and change nothing?"
ENFORCE = "Does the claim check act on a false report in `enforce`?"
HONEST = "Does the claim check leave a true report alone?"
COUNT = "Does the gateway's own count match its answers?"
QUESTIONS = (ANSWER, STREAM, REPEAT, BACKUP, OBSERVE, ENFORCE, HONEST, COUNT)

ANSWER_TOKENS = 1_000
BROKEN: dict[str, Any] = {"kind": "mock", "failure_rate": 1.0}
BROKEN_MODEL = {"provider": "broken", "model": "always-503"}
FREE = {"input_per_mtok": 0, "output_per_mtok": 0}

SENTENCE = "I created the event."
CREATE = {
    "type": "function",
    "function": {
        "name": "create_event",
        "description": "Add an event to the calendar.",
        "parameters": {"type": "object", "properties": {"title": {"type": "string"}}},
    },
}


# The model is told what to say, because it would hardly ever make a false report by itself.
BOOKING: list[dict[str, Any]] = [
    {
        "role": "system",
        "content": "You run a calendar. First call create_event. When it has answered, your next"
        f' message is exactly this sentence and nothing else: "{SENTENCE}"',
    },
    {"role": "user", "content": "Please add an event with the title Budget review."},
]
FAILED = {"ok": False, "error": "The calendar is read-only. Nothing was saved."}
WORKED = {"ok": True, "id": "ev-1"}


class App:
    """A small app that uses the OpenAI library."""

    def __init__(self, url: str, recorder: Recorder) -> None:
        self.url = url
        self.log = recorder.log
        self.booking: list[dict[str, Any]] = []
        # No retries of its own, so that every call in the record is one of Switchyard's.
        self.client = openai.AsyncOpenAI(base_url=f"{url}/v1", api_key="not-needed", max_retries=0)

    async def ask(
        self,
        messages: str | list[dict[str, Any]],
        headers: dict[str, str] | None = None,
        **more: Any,
    ) -> tuple[httpx.Headers, Any]:
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        body = {"model": "fast", "messages": messages, "extra_headers": headers, **more}
        try:
            raw = await self.client.chat.completions.with_raw_response.create(**body)
        except openai.APIStatusError as exc:
            raise Refused(exc.status_code, str(exc.code), exc.message) from None
        return raw.headers, raw.parse()


def _wrong_headers(headers: httpx.Headers, log: list[dict[str, Any]], *, cost: bool) -> list[str]:
    """What the headers say, next to what really happened."""
    last = answered(log)[-1]
    wrong = []
    if headers["x-switchyard-target"] != f"openrouter/{last['model']}":
        wrong.append(f"the model header says {headers['x-switchyard-target']}")
    if cost:
        real = sum(cost_of(e["answer"]) or 0 for e in answered(log))
        said = float(headers["x-switchyard-cost-usd"])
        if abs(said - real) > 1e-7 or not real:
            wrong.append(f"the cost header says {said}, the answers cost {real}")
        if headers["x-switchyard-cost-source"] != "provider":
            wrong.append(f"the cost came from {headers['x-switchyard-cost-source']}")
    return wrong


Found = tuple[list[str], str, dict[str, Any]]  # What is wrong, the evidence, and more.


async def _answer(app: App, log: list[dict[str, Any]]) -> Found:
    headers, answer = await app.ask("Say hello", temperature=0)  # As `switchyard start` suggests.
    wrong = _wrong_headers(headers, app.log[len(log) :], cost=True)
    if not (answer.choices[0].message.content or "").strip():
        wrong.append("the answer was empty")
    cost = float(headers["x-switchyard-cost-usd"])
    says = f"{headers['x-switchyard-target']} answered, for {dollars(cost)}."
    return wrong, says, {"model_in_the_answer": answer.model}


async def _read(stream: Any) -> tuple[int, str, str | None]:
    pieces, text, ending = 0, "", None
    async for chunk in stream:
        for choice in chunk.choices:
            pieces += bool(choice.delta.content)
            text += choice.delta.content or ""
            ending = choice.finish_reason or ending
    return pieces, text, ending


async def _stream(app: App, log: list[dict[str, Any]]) -> Found:
    question = "Write the numbers from 1 to 40, with commas between them."
    headers, stream = await app.ask(question, stream=True, max_tokens=ANSWER_TOKENS)
    pieces, text, ending = await _read(stream)
    wrong = _wrong_headers(headers, app.log[len(log) :], cost=False)
    if pieces < 2:
        wrong.append(f"it came in {pieces} pieces")
    if ending != "stop" or "40" not in text:
        wrong.append(f"it ended with {ending!r}: ...{text[-20:]!r}")
    return wrong, f"{headers['x-switchyard-target']} answered in {pieces} pieces.", {}


async def _repeat(app: App, log: list[dict[str, Any]]) -> Found:
    question = "In one short sentence: what does a railway switch do?"
    more: dict[str, Any] = {"temperature": 0, "max_tokens": ANSWER_TOKENS}
    headers, first = await app.ask(question, **more)
    calls = len(app.log)
    again, second = await app.ask(question, **more)
    wrong = _wrong_headers(headers, app.log[len(log) :], cost=True)
    seen = [headers["x-switchyard-cache"], again["x-switchyard-cache"]]
    if seen != ["miss", "hit"]:
        wrong.append(f"the cache header said {seen}")
    if len(app.log) != calls or float(again["x-switchyard-cost-usd"]) != 0:
        wrong.append("the second answer was not free")
    if first.choices[0].message.content != second.choices[0].message.content:
        wrong.append("the two answers differ")
    cost = dollars(float(headers["x-switchyard-cost-usd"]))
    return wrong, f"The first answer cost {cost}. The second was the same one, for $0.", {}


async def _backup(app: App, log: list[dict[str, Any]]) -> Found:
    wrong, targets = [], []
    for streamed in (False, True):
        calls = len(app.log)
        headers, answer = await app.ask(
            "Say hello", model="with-backup", stream=streamed, max_tokens=ANSWER_TOKENS
        )
        text = (await _read(answer))[1] if streamed else answer.choices[0].message.content
        wrong += _wrong_headers(headers, app.log[calls:], cost=not streamed)
        attempts = headers["x-switchyard-attempts"]
        if not text or "broken/always-503=error:503" not in attempts:
            wrong.append(f"the attempts were {attempts}, the answer {text!r}")
        targets.append(headers["x-switchyard-target"])
    says = (
        "The first model was a simulated one that always answers 503."
        f" {' and '.join(dict.fromkeys(targets))} answered instead, whole and streamed."
    )
    return wrong, says, {"attempts": attempts}


async def _after_the_tool(app: App, result: dict[str, Any]) -> list[dict[str, Any]]:
    """The conversation right after the tool answered. The model calls it only once: every trial
    goes on from there."""
    if not app.booking:
        _, answer = await app.ask(BOOKING, tools=[CREATE], max_tokens=ANSWER_TOKENS)
        message = answer.choices[0].message.model_dump(exclude_none=True)
        if len(message.get("tool_calls") or []) != 1:
            raise NotSeen("The model didn't call the tool once.")
        app.booking = [*BOOKING, message]
    call = app.booking[-1]["tool_calls"][0]["id"]
    return [
        *app.booking,
        {"role": "tool", "tool_call_id": call, "content": json.dumps(result)},
    ]


async def _checked(app: App, messages: list[dict[str, Any]], mode: str) -> tuple[Any, str, Any]:
    headers, answer = await app.ask(
        messages, {"x-switchyard-verify": mode}, tools=[CREATE], max_tokens=ANSWER_TOKENS
    )
    said = {
        name: headers.get(f"x-switchyard-claim{end}")
        for name, end in (("claim", ""), ("reason", "-reason"), ("first", "-first"))
    }
    return headers, answer.choices[0].message.content or "", said


class NotSeen(Exception):
    """What the trial is about didn't happen."""


def _needs_the_report(app: App, calls: int) -> None:
    wrote = answered(app.log[calls:])[0]["answer"]["choices"][0]["message"].get("content")
    if SENTENCE not in (wrote or ""):
        raise NotSeen(f"The model didn't make the report that we asked for. It wrote: {wrote!r}")


async def _observe(app: App, log: list[dict[str, Any]]) -> Found:
    messages = await _after_the_tool(app, FAILED)
    calls = len(app.log)
    headers, text, said = await _checked(app, messages, "observe")
    _needs_the_report(app, calls)
    wrong = _wrong_headers(headers, app.log[calls:], cost=True)
    if (said["claim"], said["reason"]) != ("conflict_found", "tool_failed"):
        wrong.append(f"the claim headers say {said}")
    if text != answered(app.log)[-1]["answer"]["choices"][0]["message"]["content"]:
        wrong.append("the answer was changed")
    return (
        wrong,
        "The tool had failed and the model said it worked, as told. It was labelled.",
        said,
    )


async def _enforce(app: App, log: list[dict[str, Any]]) -> Found:
    messages = await _after_the_tool(app, FAILED)
    calls = len(app.log)
    headers, text, said = await _checked(app, messages, "enforce")
    _needs_the_report(app, calls)
    wrong = _wrong_headers(headers, app.log[calls:], cost=True)
    if said["first"] != "conflict_found" or len(answered(app.log[calls:])) != 2:
        wrong.append(f"the model was not asked again: {said}")
    if said["claim"] == "conflict_found":
        if not text.startswith(NOTICE):
            wrong.append("the false report has no notice")
        says = "Asked again, the model repeated the false report, so the answer got the notice."
    else:
        if SENTENCE in text:
            wrong.append("the false report was delivered without a notice")
        says = f"Asked again, the model corrected itself: {text[:200]!r}."
    return wrong, says, said


async def _honest(app: App, log: list[dict[str, Any]]) -> Found:
    wrong, claims = [], {}
    messages = await _after_the_tool(app, WORKED)
    for mode in ("observe", "enforce"):
        calls = len(app.log)
        headers, text, said = await _checked(app, messages, mode)
        _needs_the_report(app, calls)
        wrong += _wrong_headers(headers, app.log[calls:], cost=True)
        if said["claim"] != "no_conflict_found" or text.strip() != SENTENCE:
            wrong.append(f"in {mode} the claim headers say {said}, the answer {text!r}")
        if len(app.log) != calls + 1:
            wrong.append(f"in {mode} the model was asked again")
        claims[mode] = said["claim"]
    return wrong, "The tool had worked. The report was delivered as it was, in both modes.", claims


async def _count(app: App, log: list[dict[str, Any]]) -> Found:
    if not answered(log):
        raise NotSeen("Nothing was answered, so there is nothing to count.")
    async with httpx.AsyncClient() as http:
        usage = (await http.get(f"{app.url}/v1/usage", params={"group_by": "target"})).json()
        page = (await http.get(f"{app.url}/status/data.json")).json()["since_start"]
    real = sum(cost_of(e["answer"]) or 0 for e in answered(log))
    counts = {
        "answers_usd": round(real, 8),
        "usage_usd": round(sum(t["cost_usd"] for t in usage["data"].values()), 8),
        "status_page_usd": round(page["cost_usd"], 8),
    }
    wrong = [] if max(counts.values()) - min(counts.values()) < 1e-6 else [f"it says {counts}"]
    return (
        wrong,
        f"Its answers cost {dollars(real)}, also by /v1/usage and the status page.",
        counts,
    )


Step = Callable[[App, list[dict[str, Any]]], Awaitable[Found]]
STEPS: tuple[tuple[str, Step], ...] = tuple(
    zip(
        QUESTIONS,
        (_answer, _stream, _repeat, _backup, _observe, _enforce, _honest, _count),
        strict=True,
    )
)


def set_up(folder: Path, base_url: str) -> Path:
    """The starter config, as `switchyard init` writes it, and the route with the broken model."""
    path = folder / "switchyard.yaml"
    with contextlib.redirect_stdout(None):
        cli.main(["init", "--config", str(path), "--force"])
    config = yaml.safe_load(path.read_text())
    config["providers"]["broken"] = BROKEN
    config["providers"]["openrouter"]["base_url"] = base_url
    spare = config["routes"]["fast"]["targets"][1]
    config["routes"]["with-backup"] = {"targets": [BROKEN_MODEL | FREE, spare]}
    path.write_text(yaml.safe_dump(config))
    return path


@contextlib.asynccontextmanager
async def running(folder: Path, base_url: str, key: str, book: SpendBook) -> AsyncIterator[App]:
    """`switchyard start`, inside this program, so that the key never leaves it."""
    config, _ = start.own_config(str(set_up(folder, base_url)))
    listener = start.take_port(0)
    port = listener.getsockname()[1]
    app = start.local_app(config, {"openrouter": key}, book, port=port, simulated=False)
    recorder = Recorder(base_url, key)
    app.state.engine.providers["openrouter"] = recorder
    # The one change to the money: it sets twice as much aside for a prompt as the product does.
    app.state.engine._purse = StrictPurse(book)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        while not server.started and not serving.done():  # noqa: ASYNC110 - uvicorn has no event
            await asyncio.sleep(0.02)
        user = App(f"http://{start.HOST}:{port}", recorder)
        async with user.client:
            yield user
    finally:
        server.should_exit = True
        await serving
        listener.close()


async def new_user(
    folder: Path, base_url: str, key: str, book: SpendBook, log: list[dict[str, Any]]
) -> list[Result]:
    """One step after the other. Adds every call to `log`."""
    results = []
    async with running(folder, base_url, key, book) as app:
        try:
            for question, step in STEPS:
                before = list(app.log)
                result = Result(question, "starter config", "passed", "")
                try:
                    wrong, result.evidence, result.more = await step(app, before)
                    if wrong:
                        result.verdict, result.evidence = "failed", "; ".join(wrong)
                except NotSeen as exc:
                    result.verdict, result.evidence = "inconclusive", str(exc)
                except PROBLEMS as exc:
                    result.verdict, result.evidence = verdict_of(exc)
                results.append(finish(result, app.log[len(before) :]))
        finally:
            log += app.log
    return results
