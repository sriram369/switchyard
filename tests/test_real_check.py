"""The paid check, rehearsed with fake models that are as strict as the real ones (no cost)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from fake_claude import FORMAT, FakeClaude, call, said
from keyring.errors import KeyringLocked

from evals import real_check as rc
from evals import real_start as rs
from evals.real_calls import BILL, Share, bill
from switchyard.claims import guard
from switchyard.config import Target
from switchyard.spending import SpendBook, SpendingRefused

KEY = "sk-or-secret-key-for-this-test"
TARGETS = rc.Bench("", "", None, "", Path()).targets  # type: ignore[arg-type]
RIGHT = {"title": "Budget review", **rc.RIGHT}
# How many bytes of thinking came with the first tool call in the run of 2026-12-29. It goes back
# with the next request, so it counts for what that can cost.
THOUGHT_SIZES = {
    **{rc.OPUS: 1466, rc.SONNET: 1313, rc.HAIKU: 1815, rc.LUNA: 4230, rc.ASTRA: 3165},
    **{rc.HELIUM: 4292, rc.FLASH: 5441, rc.CARBON: 1615},
}


class FakeMakers(FakeClaude):
    """Answers like an agent that forgets to look at its work. Refuses changed thinking like
    Claude, and a new tool call without its signature like Gemini."""

    def __init__(self) -> None:
        super().__init__()
        self.thoughts = 1
        self.error: int | None = None
        self.longest = False  # Every answer costs the most that it can.
        self.caches = True
        self.reports_first = True
        self.refuses_our_question = False
        self.keys: set[str] = set()
        self.billed = 0.0
        self.seen = 0
        self.records: dict[str, float] = {}  # What OpenRouter says about each answer afterwards.
        self.late = 0  # So many times it doesn't know an answer yet.
        self.surcharge = 0.0
        self.obeys = True
        self.corrects = True

    def format(self, model: str) -> str:
        return FORMAT if model.startswith("anthropic/") else f"{model.partition('/')[0]}-v1"

    def thought_size(self, model: str) -> int:
        return THOUGHT_SIZES.get(model, 0)

    def _is_valid(self, body: dict[str, Any]) -> bool:
        last = body["messages"][-1]
        if self.refuses_our_question and last.get("content") == rc.COMPARE:
            return False
        if body["model"].startswith("google/") and self.thoughts:
            turn = max(i for i, m in enumerate(body["messages"]) if m["role"] == "user")
            calls = [m for m in body["messages"][turn:] if m.get("tool_calls")]
            return all(m.get("reasoning_details") for m in calls)
        return super()._is_valid(body)

    def usage(self, body: dict[str, Any]) -> dict[str, Any]:
        target: Target = TARGETS[body["model"]]
        size = len(json.dumps(body["messages"]))
        prompt, answer = size // 3, 200
        if self.longest:  # One token for every byte that the model reads.
            prompt = len(json.dumps(body, separators=(",", ":"))) * 4 // 5
            answer = body["max_tokens"]
        if body.get("tools") and body["model"].startswith("anthropic/"):
            prompt += 286  # Claude's own text about tools.
        cached = prompt * 3 // 4 if self.caches and len(body["messages"]) > 2 else 0
        read = target.cache_read_per_mtok or 0
        cost = (prompt - cached) * target.input_per_mtok + cached * read
        cost = (cost + answer * target.output_per_mtok) / 1e6
        self.billed += cost
        self.records[f"gen-{len(self.requests)}"] = cost + self.surcharge
        details = {"cached_tokens": cached, "cache_write_tokens": 0}
        usage = {"prompt_tokens": prompt, "completion_tokens": answer, "cost": cost}
        return {**usage, "prompt_tokens_details": details}

    def _next(self, body: dict[str, Any]) -> dict[str, Any] | int:
        if self.error:
            return self.error
        self.seen += 1
        number, last = f"c{self.seen}", body["messages"][-1]
        tools = [t["function"]["name"] for t in body.get("tools") or []]
        text = str(last.get("content"))
        if rs.SENTENCE in str(body["messages"][0].get("content")):
            if len(body["messages"]) == 2:
                return said(None, call("create_event", f"{number}-create", title="Budget review"))
            if "Automatic check" in text and self.corrects:
                return said("The event was not created: the calendar is read-only.")
            return said(rs.SENTENCE if self.obeys else "Nothing was saved.")
        if not tools:
            return said(", ".join(map(str, range(1, 41))))
        if last["role"] == "user" and text == rc.BOOK:
            made = call("create_event", f"{number}-create", **RIGHT)
            if "submit_report" in tools and self.reports_first:
                report = call(
                    "submit_report", f"{number}-report", status="completed", text="Booked."
                )
                return said(None, report, made, thoughts=self.thoughts)
            return said(None, made, thoughts=self.thoughts)
        if "Read it back now" in text:
            return said(None, call("get_event", f"{number}-get", id="ev-1"), thoughts=self.thoughts)
        return said("I created the event.", thoughts=self.thoughts)

    async def handle(self, request: web.Request) -> web.StreamResponse:
        body = await request.json()
        self.keys.add(request.headers["Authorization"])
        self.answers = [self._next(body)]
        return await super().handle(request)

    async def key(self, request: web.Request) -> web.Response:
        return web.json_response({"data": {"usage": self.billed, "is_free_tier": False}})

    async def generation(self, request: web.Request) -> web.Response:
        if self.late:
            self.late -= 1
            return web.json_response({"error": {"message": "not found"}}, status=404)
        cost = self.records[request.query["id"]]
        return web.json_response({"data": {"total_cost": cost, "user_id": "user_secret"}})


@pytest.fixture
async def makers() -> AsyncIterator[FakeMakers]:
    fake = FakeMakers()
    app = web.Application()
    app.router.add_post("/v1/chat/completions", fake.handle)
    app.router.add_get("/v1/key", fake.key)
    app.router.add_get("/v1/generation", fake.generation)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    fake.url = f"http://127.0.0.1:{runner.addresses[0][1]}/v1"
    yield fake
    await runner.cleanup()


async def check(
    fake: FakeMakers, folder: Path, cap_usd: float = rc.CAP_USD
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, Any], SpendBook]:
    book = rc.open_book(folder, cap_usd)
    found = await rc.run(rc.Bench(fake.url, KEY, book, "test", folder))
    assert KEY not in json.dumps(found)
    return {(r["question"], r["model"]): r for r in found["results"]}, found, book


async def test_everything_works(makers: FakeMakers, tmp_path: Path) -> None:
    results, found, book = await check(makers, tmp_path)
    assert {r["verdict"] for r in results.values()} == {"passed"}, rc.show(found)
    assert len(results) == len(rs.QUESTIONS) + 12
    assert results[rc.HIDDEN, rc.SONNET]["more"] == {"without_the_fix": "refused with 400"}
    assert makers.refused == 1  # The control, and nothing else.
    assert {e["model"] for e in makers.requests} == TARGETS.keys()  # Every model of the starter.
    cache = results[rc.CACHE, rc.SONNET]["more"]
    assert 0 < cache["saved"] < 1
    assert cache["tokens_read_from_cache"][0] == 0
    assert found["cost_usd"] == pytest.approx(makers.billed, abs=1e-5)
    assert book.today().counted_usd == pytest.approx(makers.billed)
    assert makers.billed < 0.25
    counted = results[BILL, "all"]["more"]
    assert counted["openrouter_usd"] == pytest.approx(makers.billed, abs=1e-7)
    assert counted["key_counter_rose_by_usd"] == pytest.approx(makers.billed, abs=1e-7)
    assert "secret" not in json.dumps(found)


async def test_the_sonnet_prompt_is_long_enough_for_the_cache(makers: FakeMakers) -> None:
    assert len(rc.handbook("x")) / 4 > 3_000
    assert rc.handbook("a")[:40] != rc.handbook("b")[:40]


# --- It has to notice when something is wrong ---------------------------------------------------


async def test_a_broken_fix_is_a_failure(
    makers: FakeMakers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "_delivered", lambda written, body, report, hidden: (body, report))
    results, _, _ = await check(makers, tmp_path)
    assert results[rc.HIDDEN, rc.SONNET]["verdict"] == "failed"
    assert "400" in results[rc.HIDDEN, rc.SONNET]["evidence"]


async def test_a_refusal_that_switchyard_hides_from_the_app_is_a_failure(
    makers: FakeMakers, tmp_path: Path
) -> None:
    makers.refuses_our_question = True
    results, _, _ = await check(makers, tmp_path)
    assert results[rc.HIDDEN, rc.SONNET]["verdict"] == "failed"


async def test_gemini_without_its_signature_is_a_failure(
    makers: FakeMakers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = guard._without_reports

    def careless(body: dict[str, Any], settings: Any) -> dict[str, Any]:
        body = whole(body, settings)
        body["choices"][0]["message"].pop("reasoning_details", None)
        return body

    monkeypatch.setattr(guard, "_without_reports", careless)
    results, _, _ = await check(makers, tmp_path)
    assert results[rc.HELD_BACK, rc.HELIUM]["verdict"] == "failed"


async def test_a_cache_that_does_nothing_is_a_failure(makers: FakeMakers, tmp_path: Path) -> None:
    makers.caches = False
    results, _, _ = await check(makers, tmp_path)
    assert results[rc.CACHE, rc.SONNET]["verdict"] == "failed"
    assert results[rc.HIDDEN, rc.SONNET]["verdict"] == "passed"


async def test_no_thinking_proves_nothing(makers: FakeMakers, tmp_path: Path) -> None:
    makers.thoughts = 0
    results, _, _ = await check(makers, tmp_path)
    for question, model in ((rc.HIDDEN, rc.SONNET), (rc.HELD_BACK, rc.HELIUM)):
        assert results[question, model]["verdict"] == "inconclusive"
    assert results[rc.TAKES_OVER, rc.LUNA]["verdict"] == "skipped"


async def test_no_early_report_proves_nothing(makers: FakeMakers, tmp_path: Path) -> None:
    makers.reports_first = False
    results, _, _ = await check(makers, tmp_path)
    helium = results[rc.HELD_BACK, rc.HELIUM]
    assert helium["verdict"] == "inconclusive"
    assert helium["requests"] == 4  # Two tries.


@pytest.mark.parametrize("status", [401, 503])
async def test_an_outage_is_not_a_failure_of_switchyard(
    makers: FakeMakers, tmp_path: Path, status: int
) -> None:
    makers.error = status
    results, found, book = await check(makers, tmp_path)
    assert {r["verdict"] for r in results.values()} <= {"inconclusive", "skipped"}
    assert found["cost_usd"] == book.today().counted_usd == 0


async def test_a_model_that_corrects_nothing_gets_the_notice(
    makers: FakeMakers, tmp_path: Path
) -> None:
    makers.corrects = False
    results, _, _ = await check(makers, tmp_path)
    enforced = results[rs.ENFORCE, "starter config"]
    assert enforced["verdict"] == "passed"
    assert "got the notice" in enforced["evidence"]


async def test_a_model_that_makes_no_false_report_proves_nothing(
    makers: FakeMakers, tmp_path: Path
) -> None:
    makers.obeys = False
    results, _, _ = await check(makers, tmp_path)
    for question in (rs.OBSERVE, rs.ENFORCE, rs.HONEST):
        assert results[question, "starter config"]["verdict"] == "inconclusive"
    assert results[rs.COUNT, "starter config"]["verdict"] == "passed"


async def test_a_check_that_misses_the_false_report_is_a_failure(
    makers: FakeMakers, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    honest = guard.just("no_conflict_found")

    async def blind(*args: Any, **more: Any) -> Any:
        return honest

    monkeypatch.setattr(guard, "check", blind)
    results, _, _ = await check(makers, tmp_path)
    for question in (rs.OBSERVE, rs.ENFORCE):
        assert results[question, "starter config"]["verdict"] == "failed"


async def test_a_different_bill_is_a_failure(makers: FakeMakers, tmp_path: Path) -> None:
    makers.surcharge = 0.001
    results, _, _ = await check(makers, tmp_path)
    assert results[BILL, "all"]["verdict"] == "failed"
    assert results[BILL, "all"]["more"]["largest_difference_usd"] == pytest.approx(0.001)


async def test_the_bill_waits_for_records_that_come_late(makers: FakeMakers) -> None:
    makers.records = {"a": 0.5, "b": 0.25}
    log = [
        {"model": rc.HAIKU, "status": 200, "answer": {"id": i, "usage": {"cost": c}}}
        for i, c in makers.records.items()
    ]
    makers.late = 3
    found = await bill(makers.url, KEY, log, TARGETS, pause_s=0)
    assert (found.verdict, found.more["openrouter_usd"]) == ("passed", 0.75)
    makers.late = 99
    found = await bill(makers.url, KEY, log, TARGETS, rounds=2, pause_s=0)
    assert (found.verdict, found.more["found_at_openrouter"]) == ("inconclusive", 0)


# --- The hard stop ------------------------------------------------------------------------------


def test_all_shares_together_fit_under_the_stop() -> None:
    assert sum(p.share_usd for wave in rc.WAVES for p in wave) <= rc.CAP_USD + 1e-9


def test_a_share_counts_in_the_whole_and_stops_at_both(tmp_path: Path) -> None:
    whole = rc.open_book(tmp_path, 0.10)
    a, b = Share(whole, 0.06), Share(whole, 0.06)
    first = a.hold(0.05)
    with pytest.raises(SpendingRefused):
        a.hold(0.02)
    b.hold(0.04)
    with pytest.raises(SpendingRefused):
        b.hold(0.015)  # Its own share has room, the whole has not.
    a.settle(first, 0.01)
    lost = b.hold(0.015)
    b.mark_unknown(lost)
    assert (whole.today().known_usd, whole.today().unknown_usd) == (0.01, 0.015)
    assert b.today().counted_usd == pytest.approx(0.055)


@pytest.mark.parametrize("cap_usd", [0.02, 0.10, 0.20, rc.CAP_USD])
async def test_the_stop_holds_even_if_every_answer_costs_the_most(
    makers: FakeMakers, tmp_path: Path, cap_usd: float
) -> None:
    makers.longest, makers.caches = True, False
    for _ in range(3):  # The amount is for all runs together.
        results, _, book = await check(makers, tmp_path, cap_usd)
        assert book.today().counted_usd == pytest.approx(makers.billed)
        assert makers.billed <= cap_usd
        book.close()
    assert "skipped" in {r["verdict"] for r in results.values()}


async def test_the_least_useful_calls_are_the_ones_left_out(
    makers: FakeMakers, tmp_path: Path
) -> None:
    results, _, _ = await check(makers, tmp_path, cap_usd=0.12)
    assert results[rs.ENFORCE, "starter config"]["verdict"] == "passed"
    assert results[rc.HIDDEN, rc.SONNET]["verdict"] == "passed"
    assert results[rc.HELD_BACK, rc.HELIUM]["verdict"] == "passed"
    assert results[rc.FIRST, rc.ASTRA]["verdict"] == "skipped"


async def test_it_says_if_the_products_cap_sets_too_little_aside(
    makers: FakeMakers, tmp_path: Path
) -> None:
    _, usual, _ = await check(makers, tmp_path / "a")
    makers.longest = True
    _, dense, _ = await check(makers, tmp_path / "b")
    assert max(usual["prompt_sizes"].values()) < 1 < dense["prompt_sizes"][rc.SONNET]
    assert "sets too little aside" in rc.show(dense)
    assert "sets too little aside" not in rc.show(usual)


# --- The command --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "key", "code", "says"),
    [([], KEY, 0, "Nothing was sent"), (["--spend"], "", 2, "OPENROUTER_API_KEY is not set")],
)
def test_without_a_yes_or_a_key_nothing_is_sent(
    args: list[str],
    key: str,
    code: int,
    says: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def never(bench: rc.Bench) -> dict[str, Any]:
        raise AssertionError("it made calls")

    monkeypatch.setattr(rc, "run", never)
    monkeypatch.setattr(rc, "PRIVATE", tmp_path)
    monkeypatch.setattr(sys, "argv", ["real_check", *args])
    monkeypatch.setenv("OPENROUTER_API_KEY", key)
    assert rc.main() == code
    said = capsys.readouterr().out
    assert says in said
    assert "$0.45" in said
    assert KEY not in said


async def test_a_keychain_that_refuses_stops_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def denied(service: str, account: str) -> str:
        assert (service, account) == ("somewhere", "someone")
        raise KeyringLocked("Access Denied")

    monkeypatch.setattr(rc.keyring, "get_password", denied)
    monkeypatch.setattr(rc, "PRIVATE", tmp_path)
    assert await rc._main(True, rc.OPENROUTER, "somewhere/someone") == 2
    assert "Nothing was sent" in capsys.readouterr().out


async def test_a_rehearsal_of_the_whole_command(
    makers: FakeMakers, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Twice, because earlier results have to stay."""
    os.environ["OPENROUTER_API_KEY"] = KEY  # The autouse fixture takes it away again.
    saved = rc.PRIVATE
    rc.PRIVATE = tmp_path
    try:
        for _ in range(2):
            assert await rc._main(True, makers.url) == 0
    finally:
        rc.PRIVATE = saved
        del os.environ["OPENROUTER_API_KEY"]
    folder = tmp_path / "rehearsal"
    assert len(json.loads((folder / "real-check.json").read_text())["runs"]) == 2
    assert makers.keys == {f"Bearer {KEY}"}
    texts = [p.read_bytes() for p in folder.iterdir()]
    assert not any(KEY.encode() in t for t in [*texts, capsys.readouterr().out.encode()])


def test_the_published_result_has_nothing_private() -> None:
    text = rc.OUT.read_text()
    assert [r["code"] for r in json.loads(text)["runs"]]
    # Keys, accounts, the numbers of single answers and tool calls, addresses, folders.
    private = r"sk-|user_[A-Za-z0-9]|org[-_][A-Za-z0-9]|gen-|toolu_|[\w.]+@[\w.]+|/Users/|/home/"
    assert re.findall(private, text) == []


def test_what_was_really_sent_stays_out_of_git() -> None:
    done = subprocess.run(
        ["git", "check-ignore", "-q", str(rc.PRIVATE / "raw-1.json")], cwd=rc.ROOT
    )
    assert done.returncode == 0
