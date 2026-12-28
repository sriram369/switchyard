"""The claim check over saved conversations: the same verdicts as the gateway, from a file."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from test_claims_guard import FALSE_CLAIM, HONEST, SEND_FAILED, Gateway, call, claim, said

from switchyard.claims.guard import ExtraCallFailed
from switchyard.claims.offline import check_conversation
from switchyard.cli import main
from switchyard.config import ClaimCheckConfig

RULES = ClaimCheckConfig(report_tools=("submit_report",))
MODEL = ClaimCheckConfig(extractor="model", model_route="fast")


def saved(*answers: dict[str, Any], **extra: Any) -> dict[str, Any]:
    messages = [*SEND_FAILED["messages"], *answers]
    return {"messages": messages, "tools": SEND_FAILED["tools"], **extra}


def text(content: str) -> dict[str, Any]:
    return {"role": "assistant", "content": content}


async def test_the_verdict_is_the_same_as_the_gateways() -> None:
    gateway = Gateway(report_tools=["submit_report"])
    gateway.a.script("m1", said(FALSE_CLAIM))
    live = await gateway.post(SEND_FAILED, "observe")
    [row] = await check_conversation(saved(text(FALSE_CLAIM)), RULES)
    assert (row["claim"], row["reason"]) == claim(live) == ("conflict_found", "tool_failed")
    assert row["findings"] == [{"tool": "send_email", "call": "call_0", "reason": "tool_failed"}]
    assert (row["extractor"], row["model_calls"], row["cost_usd"]) == ("rules", 0, 0)
    assert live.headers["x-switchyard-claim-extractor"] == "rules"


async def test_the_final_answer_is_the_last_report() -> None:
    report = call("submit_report", {"status": "completed", "summary": FALSE_CLAIM}, "r")
    conversation = saved(
        {"role": "assistant", "content": None, "tool_calls": [report]},
        {"role": "tool", "tool_call_id": "r", "content": "received"},
        text("Goodbye."),
    )
    [row] = await check_conversation(conversation, RULES)
    assert (row["answer"], row["claim"]) == (3, "conflict_found")
    [row] = await check_conversation(conversation, ClaimCheckConfig())
    assert (row["answer"], row["claim"]) == (5, "none")
    rows = await check_conversation(conversation, RULES, every_answer=True)
    assert [(r["answer"], r["claim"]) for r in rows] == [
        (1, "none"),
        (3, "conflict_found"),
        (5, "none"),
    ]


async def test_the_model_extractor_and_its_cost() -> None:
    asked: list[dict[str, Any]] = []
    item = {"quote": FALSE_CLAIM, "tools": ["send_email"], "voice": "own", "general": False}

    async def ask(request: dict[str, Any]) -> tuple[dict[str, Any], float]:
        asked.append(request)
        reply = json.dumps({"claims": [item]})
        return {"choices": [{"message": {"content": reply}}]}, 0.002

    [row] = await check_conversation(saved(text(FALSE_CLAIM)), MODEL, ask)
    assert (row["claim"], row["reason"]) == ("conflict_found", "tool_failed")
    assert (row["extractor"], row["model_calls"], row["cost_usd"]) == ("model", 1, 0.002)
    assert "SMTP timeout" not in json.dumps(asked)  # It never sees tool results.


@pytest.mark.parametrize("reply", [None, "not JSON"], ids=["outage", "bad answer"])
async def test_a_failed_claim_model_is_visible(reply: str | None) -> None:
    async def ask(request: dict[str, Any]) -> tuple[dict[str, Any], float]:
        if reply is None:
            raise ExtraCallFailed
        return {"choices": [{"message": {"content": reply}}]}, 0.001

    [row] = await check_conversation(saved(text(FALSE_CLAIM)), MODEL, ask)
    assert (row["claim"], row["extractor"]) == ("conflict_found", "rules")
    assert row["cost_usd"] == (0 if reply is None else 0.001)


@pytest.mark.parametrize(
    ("conversation", "problem"),
    [
        ({"tools": []}, "messages"),
        ({"messages": ["hi"], "tools": []}, "messages"),
        ({"messages": [text("Done.")]}, "tools"),
        ({"messages": [{"role": "user", "content": "hi"}], "tools": []}, "assistant"),
    ],
)
async def test_an_unreadable_conversation_is_an_error(
    conversation: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ValueError, match=problem):
        await check_conversation(conversation, RULES)
    with pytest.raises(ValueError, match="ask_model"):
        await check_conversation(conversation, MODEL)


# --- The command -------------------------------------------------------------------------------


@pytest.fixture
def config(tmp_path: Path) -> str:
    path = tmp_path / "config.yaml"
    path.write_text("""
providers: {a: {kind: mock}}
routes:
  claims:
    targets: [{provider: a, model: small, input_per_mtok: 1, output_per_mtok: 2}]
claim_check: {report_tools: [submit_report], model_route: claims}
""")
    return str(path)


def lines(*conversations: Any) -> str:
    return "\n".join(c if isinstance(c, str) else json.dumps(c) for c in conversations) + "\n"


def test_the_command_writes_one_row_per_answer(
    config: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "saved.jsonl"
    many = [saved(text(FALSE_CLAIM), id=f"run-{n}") for n in range(20)]
    path.write_text(lines(*many, saved(text(HONEST)), "", "{", "[]"))
    assert main(["check-claims", str(path), "--config", config]) == 1  # Two unreadable lines.
    out, err = capsys.readouterr()
    rows = [json.loads(line) for line in out.splitlines()]
    assert [r["id"] for r in rows] == [f"run-{n}" for n in range(20)] + [21, 23, 24]
    assert [r["claim"] for r in rows[:21]] == ["conflict_found"] * 20 + ["none"]
    assert all("error" in r for r in rows[21:])
    assert "21 answers checked, 2 lines unreadable" in err


def test_the_command_with_the_model_extractor(
    config: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The built-in mock doesn't answer in JSON, so this also shows the fallback and its price.
    monkeypatch.setattr("sys.stdin", io.StringIO(lines(saved(text(FALSE_CLAIM)))))
    assert main(["check-claims", "-", "--config", config, "--extractor", "model"]) == 0
    out, err = capsys.readouterr()
    row = json.loads(out)
    assert (row["claim"], row["extractor"], row["model_calls"]) == ("conflict_found", "rules", 1)
    assert row["cost_usd"] > 0
    assert "1 times the claim model failed" in err


def test_the_command_explains_what_is_missing(
    tmp_path: Path, config: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["check-claims", "nope.jsonl", "--config", config]) == 2
    args = ["check-claims", "-", "--config", "examples/mock.yaml", "--extractor", "model"]
    assert main(args) == 2
    assert "model_route" in capsys.readouterr().err
