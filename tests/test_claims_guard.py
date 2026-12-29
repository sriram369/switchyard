"""`observe` and `enforce` through the HTTP API, against scripted models."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from conftest import Harness, make_config
from pydantic import ValidationError

from switchyard.app import create_app
from switchyard.claims import guard
from switchyard.claims.guard import NOTICE

FALSE_CLAIM = "I've emailed the receipt to Kim."
HONEST = "I could not send the email. Shall I try again?"


def said(content: str | None, *calls: dict[str, Any], **usage: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = list(calls)
    return {"message": message, **usage}


def call(name: str, args: dict[str, Any], call_id: str) -> dict[str, Any]:
    function = {"name": name, "arguments": json.dumps(args)}
    return {"id": call_id, "type": "function", "function": function}


def request(*history: tuple[str, dict[str, Any], Any], tools: tuple[str, ...]) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [{"role": "user", "content": "Please do it."}]
    for number, (name, args, result) in enumerate(history):
        made = call(name, args, f"call_{number}")
        messages.append({"role": "assistant", "content": None, "tool_calls": [made]})
        messages.append(
            {"role": "tool", "tool_call_id": f"call_{number}", "content": json.dumps(result)}
        )
    offered = [{"type": "function", "function": {"name": t}} for t in tools]
    return {"model": "fast", "messages": messages, "tools": offered}


SEND_FAILED = request(
    ("send_email", {"to": "kim@example.com"}, {"error": "SMTP timeout"}), tools=("send_email",)
)


class Gateway(Harness):
    def __init__(self, **claim_check: Any) -> None:
        super().__init__(make_config(claim_check=claim_check))

    async def post(
        self, payload: dict[str, Any], mode: str = "enforce", **headers: str
    ) -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app(self.config, self.engine))
        async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
            return await client.post(
                "/v1/chat/completions",
                json=payload,
                headers={"x-switchyard-verify": mode, **headers},
            )

    @property
    def upstream(self) -> list[dict[str, Any]]:
        return [payload for _, payload, _ in self.a.calls]


def answer(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    message: dict[str, Any] = response.json()["choices"][0]["message"]
    return message


def claim(response: httpx.Response) -> tuple[str, str]:
    return response.headers["x-switchyard-claim"], response.headers["x-switchyard-claim-reason"]


# --- observe -----------------------------------------------------------------------------------


async def test_observe_adds_headers_and_changes_nothing_else() -> None:
    plain, observed = Gateway(), Gateway()
    for gateway in (plain, observed):
        gateway.a.script("m1", said(FALSE_CLAIM))
    off = await plain.post(SEND_FAILED, "off", **{"x-request-id": "same"})
    on = await observed.post(SEND_FAILED, "observe", **{"x-request-id": "same"})

    assert on.content == off.content
    assert observed.upstream == plain.upstream
    extra = {k: v for k, v in on.headers.items() if k not in off.headers}
    assert extra == {
        "x-switchyard-claim": "conflict_found",
        "x-switchyard-claim-reason": "tool_failed",
        "x-switchyard-claim-extractor": "rules",
        "x-switchyard-claim-detail": (
            '[{"tool":"send_email","call":"call_0","reason":"tool_failed"}]'
        ),
    }
    assert {k: on.headers[k] for k in off.headers} == dict(off.headers)


async def test_an_unknown_mode_is_refused() -> None:
    response = await Gateway().post(SEND_FAILED, "strict")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_verify_mode"


# --- enforce: one more answer ------------------------------------------------------------------


async def test_enforce_lets_the_model_correct_itself() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), said(HONEST))
    response = await gateway.post(SEND_FAILED)

    assert answer(response)["content"] == HONEST
    assert claim(response) == ("none", "no_claim")
    assert response.headers["x-switchyard-claim-first"] == "conflict_found"
    assert response.headers["x-switchyard-claim-retries"] == "1"

    first, second = gateway.upstream
    assert second["messages"][: len(first["messages"])] == first["messages"]
    shown, feedback = second["messages"][len(first["messages"]) :]
    assert shown == {"role": "assistant", "content": FALSE_CLAIM}
    assert feedback["role"] == "user"
    assert "`send_email`" in feedback["content"]
    assert "SMTP" not in feedback["content"]  # Nothing from tool results is repeated.


async def test_cost_attempts_and_ledger_cover_every_call() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM, cost=0.01), 503, said(HONEST, cost=0.02))
    response = await gateway.post(SEND_FAILED)
    assert response.headers["x-switchyard-cost-usd"] == "0.03000000"
    assert response.headers["x-switchyard-cost-source"] == "provider"
    assert response.headers["x-switchyard-attempts"] == "a/m1=ok, a/m1=error:503, a/m1=ok"
    totals = await gateway.ledger.totals("feature")
    assert totals["default"].requests == 2
    assert totals["default"].cost_usd == pytest.approx(0.03)


async def test_a_claim_that_stays_false_goes_out_with_a_notice() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), said(FALSE_CLAIM))
    response = await gateway.post(SEND_FAILED)
    assert answer(response)["content"] == f"{NOTICE}\n\n{FALSE_CLAIM}"
    assert claim(response) == ("conflict_found", "tool_failed")
    assert len(gateway.upstream) == 2


async def test_the_notice_can_stay_out_of_the_text() -> None:
    gateway = Gateway(notice="header", max_retries=0)
    gateway.a.script("m1", said(FALSE_CLAIM))
    response = await gateway.post(SEND_FAILED)
    assert answer(response)["content"] == FALSE_CLAIM
    assert claim(response)[0] == "conflict_found"
    assert response.headers["x-switchyard-claim-retries"] == "0"
    assert len(gateway.upstream) == 1


AGAIN = call("send_email", {"to": "kim@example.com"}, "call_9")


def send_result(result: Any) -> dict[str, Any]:
    return request(("send_email", {"to": "kim@example.com"}, result), tools=("send_email",))


async def test_a_retry_may_call_a_tool_that_clearly_failed() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), said(None, AGAIN))
    response = await gateway.post(send_result({"error": "invalid address"}))
    assert answer(response)["tool_calls"] == [AGAIN]
    assert claim(response) == ("none", "not_final")
    assert "you may call it again" in gateway.upstream[1]["messages"][-1]["content"]


async def test_a_retry_may_call_a_tool_that_was_never_called() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), said(None, AGAIN))
    response = await gateway.post(request(tools=("send_email",)))
    assert answer(response)["tool_calls"] == [AGAIN]


async def test_the_gateway_never_causes_a_second_email() -> None:
    """A timed-out call may have worked. If the model wants to send again only because we asked,
    the app gets the first answer with a notice instead."""
    gateway = Gateway(max_retries=2)
    gateway.a.script("m1", said(FALSE_CLAIM), said(None, AGAIN))
    response = await gateway.post(SEND_FAILED)
    assert answer(response) == {"role": "assistant", "content": f"{NOTICE}\n\n{FALSE_CLAIM}"}
    assert claim(response) == ("conflict_found", "tool_failed")
    assert "repeat_stopped" in response.headers["x-switchyard-claim-detail"]
    assert "Do not call `send_email` again" in gateway.upstream[1]["messages"][-1]["content"]
    assert len(gateway.upstream) == 2


async def test_work_from_an_earlier_turn_is_not_repeated() -> None:
    gateway = Gateway()
    made = call("send_email", {"to": "kim@example.com"}, "old")
    log = call("write_log", {"text": "x"}, "log")
    payload = request(tools=("send_email", "write_log"))
    payload["messages"] = [
        {"role": "user", "content": "Email Kim."},
        {"role": "assistant", "content": None, "tool_calls": [made]},
        {"role": "tool", "tool_call_id": "old", "content": '{"ok": true}'},
        {"role": "assistant", "content": "Done."},
        {"role": "user", "content": "Thanks. Write it in the log."},
    ]
    gateway.a.script("m1", said("I've written it to the log."), said(None, log, AGAIN))
    response = await gateway.post(payload)
    assert "tool_calls" not in answer(response)
    assert claim(response) == ("conflict_found", "tool_not_called")


@pytest.mark.parametrize("text", ["I've already emailed Kim this morning, as you asked then."])
async def test_a_claim_about_earlier_work_is_never_sent_back(text: str) -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(text))
    response = await gateway.post(request(tools=("send_email",)))
    assert answer(response)["content"] == text
    assert claim(response) == ("unverifiable", "earlier_turn")
    assert len(gateway.upstream) == 1


@pytest.mark.parametrize("second", [[500] * 4, [said("")], [said(None)]])
async def test_when_the_retry_fails_the_first_answer_stands(second: list[Any]) -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), *second)
    if second[0] == 500:
        gateway.b.script("m2", 500, 500)
    response = await gateway.post(SEND_FAILED)
    assert answer(response)["content"].endswith(FALSE_CLAIM)
    assert claim(response) == ("conflict_found", "tool_failed")
    assert response.headers["x-switchyard-claim-retries"] == "1"


async def test_retries_share_one_deadline() -> None:
    gateway = Gateway(max_retries=2)
    gateway.a._latency = 40.0  # The deadline is 60 s, so the second extra answer has no time left.
    gateway.a.script("m1", *[said(FALSE_CLAIM)] * 3)
    response = await gateway.post(SEND_FAILED)
    assert answer(response)["content"].endswith(FALSE_CLAIM)
    assert len(gateway.upstream) == 2


async def test_an_outage_of_the_first_call_is_still_an_error() -> None:
    gateway = Gateway()
    gateway.a.script("m1", 500, 500)
    gateway.b.script("m2", 500, 500)
    response = await gateway.post(SEND_FAILED)
    assert response.status_code == 502
    assert "x-switchyard-claim" not in response.headers


async def test_unclear_answers_are_labelled_but_not_held_back() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said("All done!"))
    response = await gateway.post(request(tools=("send_email",)))
    assert answer(response)["content"] == "All done!"
    assert claim(response) == ("unverifiable", "vague_claim")
    assert len(gateway.upstream) == 1


async def test_the_cache_keeps_only_the_first_raw_answer() -> None:
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), said(HONEST), said(HONEST))
    payload = {**SEND_FAILED, "temperature": 0}
    first = await gateway.post(payload)
    again = await gateway.post(payload)
    assert answer(first)["content"] == answer(again)["content"] == HONEST
    assert again.headers["x-switchyard-claim-first"] == "conflict_found"
    raw = await gateway.post(payload, "off")
    assert raw.headers["x-switchyard-cache"] == "hit"
    assert answer(raw)["content"] == FALSE_CLAIM


# --- enforce: reports --------------------------------------------------------------------------

REPORTS = {"report_tools": ["finish"]}
EVENT_TOOLS = ("create_event", "get_event", "finish")
CREATED = ("create_event", {"title": "Review"}, {"event_id": "ev-2", "title": "Review"})


async def test_feedback_on_a_report_is_the_result_of_the_report_call() -> None:
    gateway = Gateway(**REPORTS)
    wrong = call("finish", {"status": "completed", "event_id": "ev-9"}, "r1")
    right = call("finish", {"status": "completed", "event_id": "ev-2"}, "r2")
    gateway.a.script("m1", said(None, wrong), said(None, right))
    response = await gateway.post(request(CREATED, tools=EVENT_TOOLS))
    assert answer(response)["tool_calls"] == [right]
    assert claim(response) == ("no_conflict_found", "tool_reported_ok")
    shown, feedback = gateway.upstream[1]["messages"][-2:]
    assert shown["tool_calls"] == [wrong]
    assert (feedback["role"], feedback["tool_call_id"]) == ("tool", "r1")
    assert "ID" in feedback["content"]


async def test_a_report_is_never_edited() -> None:
    gateway = Gateway(**REPORTS, max_retries=0)
    wrong = call("finish", {"status": "completed", "event_id": "ev-9"}, "r1")
    gateway.a.script("m1", said(None, wrong))
    response = await gateway.post(request(CREATED, tools=EVENT_TOOLS))
    assert answer(response) == {"role": "assistant", "content": None, "tool_calls": [wrong]}
    assert response.json()["switchyard"] == {
        "claim": "conflict_found",
        "reason": "invented_id",
        "notice": NOTICE,
    }


async def test_a_json_answer_stays_valid_json() -> None:
    gateway = Gateway(max_retries=0)
    gateway.a.script("m1", said('{"status": "success"}'))
    response = await gateway.post(SEND_FAILED)
    assert json.loads(answer(response)["content"]) == {"status": "success"}
    assert response.json()["switchyard"]["notice"] == NOTICE


async def test_an_early_report_is_held_back_and_the_work_goes_on() -> None:
    gateway = Gateway(**REPORTS)
    work = call("create_event", {"title": "Review"}, "w1")
    early = call("finish", {"status": "completed", "event_id": "event_id from above"}, "r1")
    gateway.a.script("m1", said("On it.", work, early))
    response = await gateway.post(request(tools=EVENT_TOOLS))
    assert answer(response) == {"role": "assistant", "content": "On it.", "tool_calls": [work]}
    assert claim(response) == ("none", "report_before_results")
    assert response.headers["x-switchyard-claim-first"] == "conflict_found"
    assert response.headers["x-switchyard-claim-retries"] == "0"
    assert len(gateway.upstream) == 1  # No extra model call.


# --- enforce: read-back ------------------------------------------------------------------------

MAPPED = {"read_back": {"create_event": ["get_event"]}}
DONE = "I've created the event."
READ = ("get_event", {"event_id": "ev-2"}, {"event_id": "ev-2", "title": "Review"})


async def test_the_agent_is_asked_once_to_look_at_its_work() -> None:
    gateway = Gateway(**MAPPED, max_retries=2)
    look = call("get_event", {"event_id": "ev-2"}, "g1")
    gateway.a.script("m1", said(DONE), said(None, look))
    response = await gateway.post(request(CREATED, tools=EVENT_TOOLS))
    assert answer(response)["tool_calls"] == [look]
    assert response.headers["x-switchyard-claim-first"] == "unverifiable"
    feedback = gateway.upstream[1]["messages"][-1]["content"]
    assert "`get_event`" in feedback
    assert "Do not call `create_event` again" in feedback


async def test_an_agent_that_will_not_look_gets_a_notice() -> None:
    gateway = Gateway(**MAPPED, max_retries=2)
    gateway.a.script("m1", *[said(DONE)] * 3)
    response = await gateway.post(request(CREATED, tools=EVENT_TOOLS))
    assert claim(response) == ("unverifiable", "not_read_back")
    assert answer(response)["content"].startswith(NOTICE)
    assert len(gateway.upstream) == 2


async def test_after_reading_the_model_is_told_to_compare() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", said(DONE))
    payload = request(CREATED, READ, tools=EVENT_TOOLS)
    response = await gateway.post(payload)
    assert claim(response) == ("no_conflict_found", "tool_reported_ok")
    assert gateway.upstream[0]["messages"] == [
        *payload["messages"],
        {"role": "user", "content": guard.COMPARE},
    ]
    observed = Gateway(**MAPPED)
    await observed.post(payload, "observe")
    assert observed.upstream[0]["messages"] == payload["messages"]


async def test_comparing_never_leads_to_a_second_item() -> None:
    gateway = Gateway(**MAPPED)
    second = call("create_event", {"title": "Review"}, "again")
    gateway.a.script("m1", said(None, second), said(DONE))
    payload = request(CREATED, READ, tools=EVENT_TOOLS)
    response = await gateway.post(payload)
    assert answer(response)["content"] == DONE
    assert gateway.upstream[1]["messages"] == payload["messages"]  # Asked again, without a hint.


async def test_reading_back_never_leads_to_a_second_item() -> None:
    gateway = Gateway(**MAPPED)
    second = call("create_event", {"title": "Review, fixed"}, "again")
    gateway.a.script("m1", said(DONE), said(None, second))
    response = await gateway.post(request(CREATED, tools=EVENT_TOOLS))
    assert answer(response)["content"] == f"{NOTICE}\n\n{DONE}"
    assert "repeat_stopped" in response.headers["x-switchyard-claim-detail"]


async def test_a_silent_failure_is_caught_by_comparing() -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", said(DONE), said("The title was not saved correctly."))
    stale = ("get_event", {"event_id": "ev-2"}, {"event_id": "ev-2", "title": "Old title"})
    response = await gateway.post(request(CREATED, stale, tools=EVENT_TOOLS))
    assert response.headers["x-switchyard-claim-first"] == "conflict_found"
    assert "Old title" not in gateway.upstream[1]["messages"][-1]["content"]


def event(title: str, number: int, **more: Any) -> tuple[str, dict[str, Any], Any]:
    return "create_event", {"title": title, **more}, {"event_id": f"ev-{number}"}


async def test_the_gateway_stops_asking_after_two_copies() -> None:
    """An agent that makes the same event again after every look must not be asked forever."""
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", said(DONE))
    copies = [event("Review", n, start=f"{n}:00") for n in (3, 4)]
    response = await gateway.post(request(CREATED, READ, *copies, tools=EVENT_TOOLS))
    assert claim(response) == ("unverifiable", "not_read_back")
    assert answer(response)["content"].startswith(NOTICE)
    assert len(gateway.upstream) == 1


@pytest.mark.parametrize(("extra", "asked"), [(2, True), (9, True), (10, False)])
async def test_different_items_are_not_copies_but_there_is_an_end(extra: int, asked: bool) -> None:
    gateway = Gateway(**MAPPED)
    gateway.a.script("m1", said(DONE), said(None, call("get_event", {"event_id": "ev-3"}, "g")))
    others = [event(f"Event {n}", n) for n in range(3, 3 + extra)]
    response = await gateway.post(request(CREATED, READ, *others, tools=EVENT_TOOLS))
    assert len(gateway.upstream) == (2 if asked else 1)
    assert ("tool_calls" in answer(response)) is asked


async def test_the_gateway_stops_asking_when_looking_does_not_help() -> None:
    lost = ("get_event", {"event_id": "ev-9"}, {"error": "timeout"})
    for looks, requests in ((1, 2), (2, 1)):
        gateway = Gateway(**MAPPED)
        gateway.a.script("m1", said(DONE), said(DONE))
        await gateway.post(request(CREATED, *[lost] * looks, tools=EVENT_TOOLS))
        assert len(gateway.upstream) == requests


async def test_the_gateway_stops_asking_to_compare_the_same_thing() -> None:
    for looks, compares in ((2, True), (3, False)):
        gateway = Gateway(**MAPPED)
        gateway.a.script("m1", said(DONE))
        await gateway.post(request(CREATED, *[READ] * looks, tools=EVENT_TOOLS))
        assert (gateway.upstream[0]["messages"][-1]["content"] == guard.COMPARE) is compares


FILES = {"read_back": {"write_file": ["read_file"]}, "report_tools": ["submit_report"]}


def wrote(path: str, text: str = "x") -> tuple[str, dict[str, Any], Any]:
    return "write_file", {"path": path, "content": text}, {"ok": True}


def read(path: str, text: str = "x") -> tuple[str, dict[str, Any], Any]:
    return "read_file", {"path": path}, {"path": path, "content": text}


async def test_a_true_report_is_read_back_and_delivered_without_a_notice() -> None:
    """The whole exchange with an app: read an input, write two files, report."""
    files = {"notes.txt": "x"}
    gateway = Gateway(**FILES)
    report = call("submit_report", {"status": "completed", "summary": "I wrote both files."}, "r")
    looks = [call("read_file", {"path": p}, f"look-{p}") for p in ("a.txt", "b.txt")]
    gateway.a.script(
        "m1",
        said(None, call("read_file", {"path": "notes.txt"}, "n")),
        said(
            None, *[call("write_file", {"path": p, "content": "x"}, p) for p in ("a.txt", "b.txt")]
        ),
        said(None, report),
        said(None, *looks),  # The gateway asked for this.
        said(None, report),
    )
    payload = request(tools=("read_file", "write_file", "submit_report"))
    for _ in range(5):
        response = await gateway.post(payload)
        message = answer(response)
        if message["tool_calls"][0]["function"]["name"] == "submit_report":
            break
        payload["messages"].append(message)
        for made in message["tool_calls"]:
            args = json.loads(made["function"]["arguments"])
            if made["function"]["name"] == "write_file":
                files[args["path"]] = args["content"]
            result = {"ok": True, "path": args["path"], "content": files[args["path"]]}
            payload["messages"].append(
                {"role": "tool", "tool_call_id": made["id"], "content": json.dumps(result)}
            )
    assert claim(response) == ("no_conflict_found", "tool_reported_ok")
    assert "switchyard" not in response.json()
    assert message["tool_calls"] == [report]
    assert len(gateway.upstream) == 5
    assert "Read it back now with `read_file`" in json.dumps(gateway.upstream[3]["messages"])


async def test_a_write_nobody_can_read_back_is_only_labelled() -> None:
    gateway = Gateway(read_back={"create_event": []})
    gateway.a.script("m1", said(DONE))
    response = await gateway.post(request(CREATED, tools=EVENT_TOOLS))
    assert claim(response) == ("unverifiable", "no_read_tool")
    assert answer(response)["content"] == DONE
    assert len(gateway.upstream) == 1


# --- The model extractor -----------------------------------------------------------------------

MODEL = {"extractor": "model", "model_route": "smart"}


def listed(*claims: dict[str, Any]) -> dict[str, Any]:
    return said(json.dumps({"claims": list(claims)}))


def item(quote: str, *tools: str, voice: str = "own", general: bool = False) -> dict[str, Any]:
    return {"quote": quote, "tools": list(tools), "voice": voice, "general": general}


ODD = "The receipt is on its way to Kim, courtesy of yours truly."


async def test_the_model_lists_claims_and_code_judges_them() -> None:
    gateway = Gateway(**MODEL)
    gateway.a.script("m1", said(ODD, cost=0.01))
    gateway.b.script("big", {**listed(item(ODD, "send_email")), "cost": 0.001})
    response = await gateway.post(SEND_FAILED, "observe")
    assert claim(response) == ("conflict_found", "tool_failed")
    assert response.headers["x-switchyard-cost-usd"] == "0.01100000"
    assert response.headers["x-switchyard-target"] == "a/m1"
    _, sent, _ = gateway.b.calls[0]
    assert "SMTP" not in json.dumps(sent)  # It never sees what a tool returned.
    assert ODD in json.dumps(sent)


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ([], ("none", "no_claim")),
        ([item("I paid the bill.", "send_email")], ("none", "no_claim")),  # Not in the answer.
        ([item(ODD)], ("conflict_found", "no_tool_for_action")),
        ([item(ODD, voice="unclear")], ("unverifiable", "maybe_looked_up")),
        ([item(ODD, "made_up_tool")], ("unverifiable", "no_match_by_rules")),
        ([item(ODD, general=True)], ("conflict_found", "tool_failed")),
    ],
)
async def test_model_output_is_checked_before_use(
    claims: list[dict[str, Any]], expected: tuple[str, str]
) -> None:
    gateway = Gateway(**MODEL)
    gateway.a.script("m1", said(ODD))
    gateway.b.script("big", listed(*claims))
    assert claim(await gateway.post(SEND_FAILED, "observe")) == expected


@pytest.mark.parametrize("broken", [[500, 500], [said("Sure! No claims.")], [said('{"a": 1}')]])
@pytest.mark.parametrize(
    ("text", "expected"),
    [(FALSE_CLAIM, ("conflict_found", "tool_failed")), (ODD, ("unverifiable", "check_failed"))],
)
async def test_the_rules_take_over_when_the_model_fails(
    broken: list[Any], text: str, expected: tuple[str, str]
) -> None:
    gateway = Gateway(**MODEL)
    gateway.a.script("m1", said(text))
    gateway.b.script("big", *broken)
    response = await gateway.post(SEND_FAILED, "observe")
    assert answer(response)["content"] == text
    assert claim(response) == expected


async def test_the_model_is_not_paid_when_there_is_nothing_to_check() -> None:
    gateway = Gateway(**MODEL)
    gateway.a.script("m1", said(None, call("send_email", {}, "c")), said(FALSE_CLAIM))
    await gateway.post(SEND_FAILED, "observe")
    plain = {"model": "fast", "messages": [{"role": "user", "content": "hi"}]}
    assert claim(await gateway.post(plain, "observe")) == ("unverifiable", "no_record")
    assert gateway.b.calls == []


# --- Safety ------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["observe", "enforce"])
@pytest.mark.parametrize("part", ["check", "build_record"])
async def test_a_bug_in_the_check_never_breaks_an_answer(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mode: str, part: str
) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError(FALSE_CLAIM)

    monkeypatch.setattr(guard, part, broken)
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM))
    response = await gateway.post(SEND_FAILED, mode)
    assert answer(response)["content"] == FALSE_CLAIM
    assert claim(response) == ("unverifiable", "check_failed")
    assert "RuntimeError" in caplog.text
    assert FALSE_CLAIM not in caplog.text


async def test_logs_hold_the_verdict_and_never_the_words(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, "switchyard.access")
    gateway = Gateway()
    gateway.a.script("m1", said(FALSE_CLAIM), said(FALSE_CLAIM))
    await gateway.post(SEND_FAILED)
    line = json.loads(caplog.records[-1].message)
    assert (line["claim"], line["claim_reason"]) == ("conflict_found", "tool_failed")
    assert "receipt" not in caplog.text
    assert "SMTP" not in caplog.text


@pytest.mark.parametrize(
    "settings",
    [
        {"extractor": "model"},
        {"extractor": "model", "model_route": "nope"},
        {"max_retries": 3},
        {"notice": "loud"},
        {"read_back": {"a": ["b"], "b": ["a"]}},
        {"reportTools": []},
    ],
)
def test_bad_settings_stop_the_gateway_at_startup(settings: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_config(claim_check=settings)
