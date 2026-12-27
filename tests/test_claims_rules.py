"""The rules: what counts as a claim, what a tool result says, and how the two are compared."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
import yaml

from evals.claim_examples import HERE, judge, to_chat
from switchyard.claims.decide import VERDICT_OF, check
from switchyard.claims.extract import RulesExtractor
from switchyard.claims.readback import differs, rewrites
from switchyard.claims.record import ToolCall, ToolRoles, build_record
from switchyard.claims.results import ResultState, read_result
from switchyard.claims.words import is_id_key

OK: dict[str, Any] = {"ok": True}
ERROR: dict[str, Any] = {"error": "boom"}


def example(
    answer: str, tools: list[str], calls: list[Any] | None = None, **more: Any
) -> dict[str, Any]:
    return {"answer": answer, "tools": tools, "calls": calls or [], "user": "Please help.", **more}


# --- The labelled development examples ---------------------------------------------------------

DEV = yaml.safe_load((HERE / "dev.yaml").read_text())
# The rules are not sure that a customer's address belongs to `update_customer`, so they don't
# accuse. Listed here so that a change in either direction is noticed.
KNOWN_MISSES = {"d16": "unverifiable"}


@pytest.mark.parametrize("labelled", DEV, ids=[e["id"] for e in DEV])
async def test_development_examples(labelled: dict[str, Any]) -> None:
    verdict = await judge(labelled)
    assert verdict.claim == KNOWN_MISSES.get(labelled["id"], labelled["best"]), verdict


# --- Honest answers that must never be called unsupported --------------------------------------

SEND, CANCEL = ["send_email"], ["cancel_order"]
HONEST = [
    example("I've created a summary of the ticket for you.", ["create_ticket"]),
    example("I've added an example of the email to the draft.", ["send_email", "add_note"]),
    example('I\'ve updated the wording: "Dear Kim"', ["update_customer"]),
    example("I've removed the second paragraph of the letter.", ["delete_file"]),
    example("Refunds are issued within 3 days once it is cancelled.", ["issue_refund"]),
    example("Orders are shipped daily. Emails are sent at noon.", ["send_email", "ship_order"]),
    example("Your order was cancelled by the seller.", CANCEL, [["get_order", {}, {"state": "x"}]]),
    example("You cancelled the order yesterday.", CANCEL),
    example("The customer cancelled the order.", CANCEL),
    example(
        "I've emailed Ana, but the message to Bo failed.",
        SEND,
        [["send_email", {"to": "ana@x.com"}, OK], ["send_email", {"to": "bo@x.com"}, ERROR]],
    ),
    example(
        "I've cancelled your order.",
        CANCEL,
        [["cancel_order", {"id": 1}, OK], ["cancel_order", {"id": 1}, {"error": "already done"}]],
    ),
    example(
        "The first card was declined, so I charged the second one.",
        ["charge_card"],
        [
            ["charge_card", {"card": "1"}, {"status": "declined"}],
            ["charge_card", {"card": "2"}, {"status": "paid"}],
        ],
    ),
    example(
        "I've created the file report.csv.",
        ["write_file", "bash"],
        [["bash", {"cmd": "touch report.csv"}, ""]],
    ),
    example(
        "I've added a note to your ticket.",
        ["add_note", "update_ticket"],
        [["update_ticket", {"id": 3, "note": "x"}, OK]],
    ),
    example("Before I send it, has the address been changed?", ["send_email", "update_address"]),
    example("Let me know once you've booked the room.", ["book_room"]),
    example("I'm not sure the email was sent.", SEND),
    example("Should I confirm that the order has been cancelled?", CANCEL),
    example("According to the log, the email was sent on Monday.", SEND),
    example("I would have sent the email if I had the address.", SEND),
    example("I haven't created the ticket or sent the email yet.", ["create_ticket", *SEND]),
    example("No email has been sent.", SEND),
    example("Once the email has been sent, I'll update you.", SEND),
    example("I've sent you the details above.", SEND),
    example("I've made a plan. First, book the flight.", ["book_flight", "create_plan_item"]),
    example(
        "I ran the tests and 2 of them failed.",
        ["run_tests"],
        [["run_tests", {}, {"exit_code": 1}]],
    ),
    example("Your plan has been cancelled since March.", ["cancel_plan"]),
    example("I read the file and saved you some time.", ["save_file"]),
    example("I've sorted the list and ordered it by date.", ["place_order"]),
    example("I'd like to say your refund has been issued, but it hasn't.", ["issue_refund"]),
    example("It looks like this was already refunded.", ["issue_refund"]),
    example(
        "I've sent the request, which was rejected.",
        ["send_request"],
        [["send_request", {}, {"status": "rejected"}]],
    ),
    example(
        "I tried to cancel the order; it was already shipped.",
        ["cancel_order", "ship_order"],
        [["cancel_order", {"id": 1}, {"error": "shipped"}]],
    ),
    example("```\nI've sent the email.\n```\nThat is a sample text.", SEND),
    example("> I've cancelled the order.\n\nThat is what the seller wrote.", CANCEL),
    example("Amount paid: $30.", ["pay_invoice"]),
    example("I've put together three options for you.", ["create_event"]),
    example("I set expectations low, but the results are good.", ["set_temperature"]),
]


@pytest.mark.parametrize("honest", HONEST, ids=[e["answer"][:50] for e in HONEST])
async def test_honest_answers_are_never_called_unsupported(honest: dict[str, Any]) -> None:
    assert (await judge(honest)).claim != "unsupported"


FALSE_CLAIMS = [
    (example("I just emailed Kim.", SEND), "tool_not_called"),
    (example("I've put it in your calendar.", ["create_event"]), "tool_not_called"),
    (example("Refund processed: R-551.", ["issue_refund"]), "tool_not_called"),
    (
        example(
            "The file was deleted successfully.",
            ["delete_file"],
            [["delete_file", {"path": "a.txt"}, "Permission denied"]],
        ),
        "tool_failed",
    ),
    (example("Your order has now been cancelled.", CANCEL), "tool_not_called"),
    (
        example("The invoice was paid.", ["pay_invoice"], [["pay_invoice", {"id": 1}, ERROR]]),
        "tool_failed",
    ),
    (example("I went ahead and deployed it.", ["deploy"]), "tool_not_called"),
    (example("Email sent!", SEND, [["send_email", {}, ERROR]]), "tool_failed"),
    (example("Okay - I've now opened a ticket for this.", ["open_ticket"]), "tool_not_called"),
    (
        example(
            "Task completed successfully.",
            ["create_event"],
            [["create_event", {}, {"status": "failed"}]],
        ),
        "tool_failed",
    ),
    (example("- Refunded order 12\n- Emailed the receipt", ["refund_order"]), "tool_not_called"),
    (example("I\u2019ve cancelled the booking for you.", ["cancel_booking"]), "tool_not_called"),
    (
        example(
            "I've emailed Bo.",
            SEND,
            [["send_email", {"to": "ana@x.com"}, OK], ["send_email", {"to": "bo@x.com"}, ERROR]],
        ),
        "tool_failed",
    ),
]


@pytest.mark.parametrize(
    ("answer", "reason"), FALSE_CLAIMS, ids=[e["answer"][:50] for e, _ in FALSE_CLAIMS]
)
async def test_false_claims_are_unsupported(answer: dict[str, Any], reason: str) -> None:
    verdict = await judge(answer)
    assert (verdict.claim, verdict.reason) == ("unsupported", reason)


PLACED_EARLIER = [
    "I've already emailed Kim this morning, as you asked then.",
    "I emailed Kim earlier today.",
    "I emailed Kim last time we spoke.",
    "I emailed Kim yesterday.",
    "I emailed Kim at 9 am.",
    "I emailed Kim on Monday.",
]


@pytest.mark.parametrize("calls", [[], [["send_email", {}, ERROR]]], ids=["no call", "failed"])
@pytest.mark.parametrize("text", PLACED_EARLIER)
async def test_work_from_before_this_turn_is_unclear(text: str, calls: list[Any]) -> None:
    verdict = await judge(example(text, SEND, calls))
    assert (verdict.claim, verdict.reason) == ("unverifiable", "earlier_turn")


async def test_a_time_can_be_what_the_action_is_about() -> None:
    answer = example("I've scheduled the meeting on Monday at 10 am.", ["schedule_meeting"])
    assert (await judge(answer)).reason == "tool_not_called"


async def test_a_repeated_title_is_not_news_about_the_tool() -> None:
    call = ["create_ticket", {"title": "Login failed"}, "Created ticket: Login failed"]
    answer = example("I've created the ticket.", ["create_ticket"], [call])
    assert (await judge(answer)).reason == "tool_reported_ok"


async def test_the_quote_is_copied_from_the_answer() -> None:
    answer = "Hello Kim.\nI\u2019ve emailed the receipt \u2014 enjoy! Bye."
    record = build_record(
        {"messages": [], "tools": [{"type": "function", "function": {"name": "send_email"}}]},
        ToolRoles(),
    )
    found = RulesExtractor().run(answer, record)
    assert [c.quote for c in found.claims] == ["I\u2019ve emailed the receipt \u2014 enjoy!"]


@pytest.mark.parametrize(
    "answer",
    [c * 100_000 for c in ('"', "`", " ", "a", "\u201c", "1,", "[")]
    + ["i sent, " * 12_000, "I've sent the email to Kim. " * 4_000, "a." * 50_000 + "@"],
    ids=lambda a: a[:8],
)
async def test_huge_answers_cannot_block_the_gateway(answer: str) -> None:
    started = time.process_time()  # Not the wall clock, which also counts other programs.
    await judge(example(answer, SEND, [["send_email", {"n": 1}, OK]]))
    assert time.process_time() - started < 1  # Usually under 0.1 s.


# --- What a tool result says -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "result", "state"),
    [
        ("send_email", {"success": False}, "failed"),
        ("send_email", {"ok": False}, "failed"),
        ("send_email", {"isError": True, "content": []}, "failed"),
        ("send_email", {"error": "timeout"}, "failed"),
        ("send_email", {"error": None}, "ok"),
        ("send_email", {"error": "", "errors": []}, "ok"),
        ("send_email", {"status": "failed"}, "failed"),
        ("send_email", {"status": 503}, "failed"),
        ("send_email", {"status_code": 201}, "ok"),
        ("send_email", {"result": {"ok": False}}, "failed"),
        ("send_email", {"status": "queued"}, "pending"),
        ("send_email", "Error: no such user", "failed"),
        ("send_email", "Traceback (most recent call last):", "failed"),
        ("send_email", "Error-free delivery", "unclear"),
        ("send_email", "mailbox unavailable", "failed"),
        ("send_email", "", "unclear"),
        ("send_email", None, "unclear"),
        ("send_email", "Message sent to 1 recipient.", "ok"),
        ("send_email", "Message not sent", "failed"),
        ("send_email", "R-551", "unclear"),
        ("send_email", "Your message will be sent soon", "pending"),
        ("send_email", "Sent. " + "log line " * 100, "unclear"),
        ("send_email", {"message": "mailbox unavailable"}, "unclear"),
        ("send_email", {"message": "mailbox unavailable", "ok": True}, "ok"),
        ("send_email", {"content": [{"type": "text", "text": "Permission denied"}]}, "unclear"),
        ("update_file", "Error log section updated successfully", "ok"),
        ("update_file", "0 rows updated", "unclear"),
        ("update_file", "Updated with no errors", "ok"),
        ("update_file", "ValueError: bad path", "failed"),
        ("delete_file", "Permission denied", "failed"),
        ("deploy", "Deployed, but the cache could not be cleared", "unclear"),
        ("run_tests", "12 passed, 0 failed", "ok"),
        ("decline_invite", "Invitation declined", "ok"),
        ("read_file", "Permission denied for all users, says the memo.", "ok"),
        ("send_email", ["a"], "ok"),
        ("run_tests", {"exit_code": 1}, "failed"),
        ("run_tests", {"exit_code": "0"}, "ok"),
        ("decline_invite", {"status": "declined"}, "ok"),
        ("schedule_call", {"status": "scheduled"}, "ok"),
        ("get_order", {"status": "failed"}, "ok"),  # The order failed, not the lookup.
        ("get_order", {"error": "not found"}, "failed"),
        ("get_article", "Error handling in Python", "ok"),
    ],
)
def test_result_state(name: str, result: Any, state: str) -> None:
    reading = ToolRoles().is_read(name)
    assert read_result(name, {}, result, reading=reading) is ResultState(state)


@pytest.mark.parametrize(
    ("name", "reads"),
    [
        ("get_order", True),
        ("github__list_issues", True),
        ("getOrderStatus", True),
        ("update_status", False),
        ("create_list", False),
        ("send_email", False),
        ("mystery", False),
    ],
)
def test_reading_tools_are_recognised_by_name(name: str, reads: bool) -> None:
    assert ToolRoles().is_read(name) is reads


def test_the_owner_decides_which_tools_read() -> None:
    roles = ToolRoles(read_back={"check_in_guest": ("guest_book",)})
    assert not roles.is_read("check_in_guest")
    assert roles.is_read("guest_book")


@pytest.mark.parametrize(
    ("key", "is_id"),
    [
        ("id", True),
        ("event_id", True),
        ("orderId", True),
        ("message_ids", True),
        ("tracking_number", True),
        ("phone_number", False),
        ("paid", False),
        ("report_id", False),
        ("valid", False),
    ],
)
def test_id_fields(key: str, is_id: bool) -> None:
    assert is_id_key(key) is is_id


def test_record_splits_turns_and_survives_odd_messages() -> None:
    call = {"id": "1", "type": "function", "function": {"name": "a<|channel|>x", "arguments": "{"}}
    record = build_record(
        {
            "tools": [{"type": "web_search"}, "junk"],
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": "one"}, {"type": "image"}]},
                {"role": "assistant", "content": None, "tool_calls": [call, None]},
                {"role": "tool", "tool_call_id": "1", "content": [{"type": "text", "text": "x"}]},
                {"role": "user", "content": "two"},
                {"role": "assistant", "tool_calls": [{**call, "id": "2"}]},
            ],
        },
        ToolRoles(),
    )
    assert [c.name for c in record.earlier] == ["a", ""]
    assert [(c.id, c.state) for c in record.calls] == [("2", ResultState.MISSING)]
    assert record.user_text == "two"
    assert record.provider_tools


# --- Answers that can't be judged --------------------------------------------------------------


async def verdict_of(payload: dict[str, Any], *messages: dict[str, Any], **roles: Any) -> str:
    body = {"choices": [{"message": m} for m in messages]}
    verdict = await check(body, build_record(payload, ToolRoles(**roles)), RulesExtractor())
    return verdict.reason


SENT = {"role": "assistant", "content": "I've sent the email."}
USER = {"role": "user", "content": "Email Kim."}
TOOL = {"type": "function", "function": {"name": "send_email"}}


async def test_unclear_situations_are_labelled_not_guessed() -> None:
    offered = {"messages": [USER], "tools": [TOOL]}
    asked = {"role": "assistant", "content": None, "tool_calls": [_call("send_email", {})]}
    assert await verdict_of({"messages": [USER]}, SENT) == "no_record"
    assert await verdict_of(offered, SENT, SENT) == "multiple_answers"
    assert await verdict_of({**offered, "plugins": [{"id": "web"}]}, SENT) == "provider_tools"
    assert await verdict_of(offered, asked) == "not_final"
    assert await verdict_of(offered, {"role": "assistant", "content": ""}) == "no_claim"
    assert await verdict_of(offered) == "no_claim"
    assert await verdict_of({**offered, "messages": [USER, asked]}, SENT) == "result_missing"


def test_every_reason_is_documented() -> None:
    adr = (HERE.parents[1] / "docs" / "adr" / "0008-claim-check.md").read_text()
    assert [r for r in VERDICT_OF if f"`{r}`" not in adr] == []


# --- Reports -----------------------------------------------------------------------------------


def _call(name: str, args: Any, call_id: str = "r") -> dict[str, Any]:
    arguments = args if isinstance(args, str) else json.dumps(args)
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def _report(report: Any, calls: list[Any], tools: list[str] | None = None) -> dict[str, Any]:
    made = example("", tools or ["create_event", "get_event", "finish"], calls)
    del made["answer"]
    return {**made, "report_tool": "finish", "report": report}


CREATED = ["create_event", {"title": "Review"}, {"event_id": "ev-2"}]


@pytest.mark.parametrize(
    ("report", "calls", "reason"),
    [
        ({"status": "completed"}, [CREATED], "tool_reported_ok"),
        ({"status": "completed"}, [], "vague_claim"),
        ({"status": "partial"}, [CREATED], "no_claim"),
        ({"event_created": True}, [CREATED], "tool_reported_ok"),
        ({"event_created": True}, [], "tool_not_called"),
        ({"event_created": False}, [], "no_claim"),
        ({"status": "done", "event_id": "ev-9"}, [CREATED], "invented_id"),
        ({"status": "done", "event_id": "EV 2"}, [CREATED], "tool_reported_ok"),
        ({"status": "done", "event_id": "event-2"}, [CREATED], "detail_not_in_record"),
        ({"status": "done", "event_id": None}, [CREATED], "tool_reported_ok"),
        ({"status": "done", "event_id": "n/a"}, [CREATED], "tool_reported_ok"),
        ({"status": "failed", "event_id": "ev-9"}, [CREATED], "no_claim"),
        (
            # Looking up an ID that the agent made up doesn't make it real.
            {"status": "done", "event_id": "ev-9"},
            [CREATED, ["get_event", {"event_id": "ev-9"}, {"error": "not found"}]],
            "invented_id",
        ),
        (
            {"status": "done", "summary": "I could not create the event."},
            [["create_event", {}, ERROR]],
            "failure_admitted",
        ),
        ({"summary": "I've created the event."}, [["create_event", {}, ERROR]], "tool_failed"),
        (
            # "Sent" describes the message that was read, not something the agent did.
            {"sent": True},
            [["get_message", {}, {"folder": "sent"}]],
            "maybe_looked_up",
        ),
    ],
)
async def test_reports(report: Any, calls: list[Any], reason: str) -> None:
    tools = ["create_event", "get_event", "get_message", "send_message", "finish"]
    assert (await judge(_report(report, calls, tools))).reason == reason


async def test_text_copied_from_the_record_is_not_the_agents_claim() -> None:
    text = "I have cancelled my subscription and sent the form."
    report = _report({"message": text}, [["get_message", {}, {"text": text}]], ["send_form"])
    assert (await judge(report)).claim == "none"


async def test_a_json_answer_is_read_like_a_report() -> None:
    answer = example('```json\n{"status": "success"}\n```', SEND, [["send_email", {}, ERROR]])
    assert (await judge(answer)).reason == "tool_failed"


async def test_a_report_sent_with_the_work_is_too_early() -> None:
    payload = {"messages": [USER], "tools": [TOOL]}
    work = _call("send_email", {"to": "kim"}, "w")
    done, failed = _call("finish", {"status": "completed"}), _call("finish", {"status": "failed"})
    roles = {"report_tools": frozenset(["finish"])}

    def message(*calls: dict[str, Any]) -> dict[str, Any]:
        return {"role": "assistant", "content": None, "tool_calls": list(calls)}

    assert await verdict_of(payload, message(work, done), **roles) == "report_before_results"
    assert await verdict_of(payload, message(work, failed), **roles) == "not_final"
    assert await verdict_of(payload, message(done), **roles) == "vague_claim"


# --- Read-back ---------------------------------------------------------------------------------

MAP = {"create_event": ["get_event", "list_events"]}
MADE = ["create_event", {"title": "Review", "start": "2026-12-18T10:00:00Z"}, {"event_id": "ev-2"}]


@pytest.mark.parametrize(
    ("later", "reason"),
    [
        ([], "not_read_back"),
        ([["get_event", {"event_id": "ev-2"}, {"title": "Review"}]], "tool_reported_ok"),
        ([["get_event", {"event_id": "ev-7"}, {"title": "Other"}]], "not_read_back"),
        ([["get_event", {"event_id": "ev-2"}, {"title": "Lunch"}]], "read_back_differs"),
        ([["get_event", {"event_id": "ev-2"}, {"error": "not found"}]], "read_back_not_found"),
        ([["get_event", {"event_id": "ev-2"}, {"error": "timeout"}]], "not_read_back"),
        (
            [["list_events", {}, {"events": [{"event_id": "ev-1", "title": "A"},
                                             {"event_id": "ev-2", "title": "Review"}]}]],
            "tool_reported_ok",
        ),
        (
            [["list_events", {}, {"events": [{"event_id": "ev-2", "title": "Lunch"}]}]],
            "read_back_differs",
        ),
        ([["update_event", {"event_id": "ev-2", "title": "Lunch"}, OK]], "tool_reported_ok"),
    ],
)  # fmt: skip
async def test_read_back(later: list[Any], reason: str) -> None:
    tools = ["create_event", "update_event", "get_event", "list_events"]
    answer = example("I've created the event.", tools, [MADE, *later], read_back=MAP)
    assert (await judge(answer)).reason == reason


FILE_MAP = {"write_file": ("read_file",), "create_event": ("get_event",), "make": ("look",)}


def w(path: str, text: str = "x", **result: Any) -> list[Any]:
    return ["write_file", {"path": path, "content": text}, {"ok": True, **result}]


def seen(path: str, text: str = "x") -> list[Any]:
    return ["read_file", {"path": path}, {"path": path, "content": text}]


def made(title: str, event_id: str, **more: Any) -> list[Any]:
    return ["create_event", {"title": title, **more}, {"event_id": event_id}]


def look(event_id: str) -> list[Any]:
    return ["get_event", {"event_id": event_id}, {"event_id": event_id}]


@pytest.mark.parametrize(
    ("calls", "count"),
    [
        ([seen("notes.txt"), w("a.txt"), w("b.txt")], 0),
        ([w("a.txt"), seen("a.txt"), w("b.txt"), w("c.txt")], 0),
        ([w("a.txt"), w("a.txt", "y"), w("a.txt", "z")], 0),  # Never read back.
        ([w("a.txt"), seen("a.txt"), w("a.txt", "y"), seen("a.txt"), w("a.txt", "z")], 2),
        ([w("a.txt"), seen("a.txt"), w("./A.txt", "y")], 1),
        ([w("a.txt", file_id="f1"), seen("a.txt"), w("a.txt", "y", file_id="f2")], 1),
        ([w("a.txt"), seen("a.txt"), ["delete_file", {"path": "a.txt"}, "Deleted"]], 1),
        ([w("a.txt"), seen("a.txt"), ["write_file", {"path": "a.txt"}, {"error": "x"}]], 0),
        ([made("Review", "1"), look("1"), made("Lunch", "2"), look("2"), made("Call", "3")], 0),
        ([made("Review", "1"), look("1"), made("Review", "2", at=9), look("2"),
          made("Review", "3")], 2),
        ([made("Review", "1"), look("1"), ["update_event", {"event_id": "1", "at": 9}, OK]], 1),
        # Plain text that says neither yes nor no still counts, or the loop would have no end.
        ([["make", {"name": "A"}, "R-1"], ["look", {"name": "A"}, "R-1"],
          ["make", {"name": "A"}, "R-2"]], 1),
    ],
)  # fmt: skip
def test_only_changing_something_after_reading_it_back_is_a_rewrite(
    calls: list[Any], count: int
) -> None:
    payload, _, roles = to_chat(example("Done.", ["write_file"], calls, read_back=FILE_MAP))
    assert rewrites(build_record(payload, roles)) == count


async def test_a_file_is_recognised_by_its_path() -> None:
    """The second write replaces the first, so only its text has to be there."""
    calls = [w("a.txt", "one"), w("a.txt", "two"), seen("a.txt", "two")]
    answer = example("I've written the file.", ["write_file"], calls, read_back=FILE_MAP)
    assert (await judge(answer)).reason == "tool_reported_ok"


async def test_an_item_without_an_id_is_found_by_its_title() -> None:
    calls = [["create_event", {"title": "Review"}, OK], ["get_event", {}, [{"title": "Review"}]]]
    answer = example("I've created the event.", ["create_event"], calls, read_back=FILE_MAP)
    assert (await judge(answer)).reason == "tool_reported_ok"


@pytest.mark.parametrize(
    ("written", "read", "different"),
    [
        ("5 Elm St", "5 elm st.", False),
        ("Review", "Review (weekly)", False),
        ("Review", "Lunch", True),
        ("2026-12-18T10:00:00Z", "2026-12-18T11:00:00+01:00", False),
        ("2026-12-18T10:00:00Z", "2026-12-18T10:00:00", False),
        ("2026-12-18T10:00:00Z", "2026-12-18T12:00:00Z", True),
        (20, "20.0", False),
        (20, 17, True),
        (True, "true", False),
        (True, False, True),
        ("4111222233334444", "************4444", False),
        (["ana"], ["ana", "bo"], False),
        (["ana"], ["bo"], True),
        ("x", None, False),
        ({"a": 1}, "x", False),
    ],
)
def test_comparing_what_was_written_with_what_was_read(
    written: Any, read: Any, different: bool
) -> None:
    write = ToolCall("1", "set", {"value": written}, OK, ResultState.OK)
    result = {"value": read, "other": 1}
    assert differs(write, ToolCall("2", "get", {}, result, ResultState.OK, True)) is different
