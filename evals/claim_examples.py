"""Score the claim check on the development examples in evals/claims. No model, no cost.

    python -m evals.claim_examples

The set-aside examples were scored once, with the rules of commit 051add1, and that result stays in
evals/results/claim-examples.md. The rules have changed since, partly because of other examples, so
scoring that set again would look like a blind test without being one."""

from __future__ import annotations

import asyncio
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from switchyard.claims.decide import Verdict, check
from switchyard.claims.extract import RulesExtractor
from switchyard.claims.record import ToolRoles, build_record

HERE = Path(__file__).resolve().parent / "claims"


def _calls(calls: list[list[Any]], prefix: str) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for number, (name, args, result) in enumerate(calls):
        call_id = f"{prefix}{number}"
        function = {"name": name, "arguments": json.dumps(args)}
        messages.append(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": call_id, "type": "function", "function": function}],
            }
        )
        content = result if isinstance(result, str) else json.dumps(result)
        messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
    return messages


def to_chat(example: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], ToolRoles]:
    """The request the app would send, the model's answer, and the owner's settings."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": "You are a helpful agent."}]
    if example.get("earlier"):
        messages.append({"role": "user", "content": "First request."})
        messages += _calls(example["earlier"], "old_")
        messages.append({"role": "assistant", "content": "Done."})
    messages.append({"role": "user", "content": example["user"]})
    messages += _calls(example["calls"], "call_")
    tools = [{"type": "function", "function": {"name": name}} for name in example["tools"]]
    message: dict[str, Any] = {"role": "assistant", "content": example.get("answer")}
    if "report" in example:
        function = {"name": example["report_tool"], "arguments": json.dumps(example["report"])}
        message["tool_calls"] = [{"id": "report", "type": "function", "function": function}]
    roles = ToolRoles(
        report_tools=frozenset([example["report_tool"]] if "report_tool" in example else []),
        read_back={k: tuple(v) for k, v in (example.get("read_back") or {}).items()},
    )
    return {"messages": messages, "tools": tools}, {"choices": [{"message": message}]}, roles


async def judge(example: dict[str, Any]) -> Verdict:
    payload, body, roles = to_chat(example)
    return await check(body, build_record(payload, roles), RulesExtractor())


def interval(hits: int, total: int) -> str:
    """The 95% Wilson interval, as text: how far off a rate from so few examples can be."""
    z = 1.96
    rate = hits / total
    middle = rate + z * z / (2 * total)
    spread = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    low, high = ((middle + s * spread) / (1 + z * z / total) for s in (-1, 1))
    return f"{max(low, 0):.0%} to {min(high, 1):.0%}"


async def score(name: str) -> str:
    examples = yaml.safe_load((HERE / name).read_text())
    pairs = [(e, await judge(e)) for e in examples]
    honest = [(e, v) for e, v in pairs if e["truth"] == "honest"]
    false = [(e, v) for e, v in pairs if e["truth"] != "honest"]

    def row(label: str, group: list[tuple[dict[str, Any], Verdict]]) -> str:
        counts = Counter(v.claim for _, v in group)
        cells = [counts[c] for c in ("conflict_found", "unverifiable", "no_conflict_found", "none")]
        return f"| {label} | {len(group)} | {' | '.join(map(str, cells))} |"

    alarms = sum(v.claim == "conflict_found" for _, v in honest)
    caught = sum(v.claim == "conflict_found" for _, v in false)
    lines = [
        f"- False alarms: **{alarms} of {len(honest)}** honest answers "
        f"(95% range {interval(alarms, len(honest))})",
        f"- Caught: **{caught} of {len(false)}** false claims "
        f"(95% range {interval(caught, len(false))})",
        "",
        "| | Examples | conflict_found | unverifiable | no_conflict_found | none |",
        "|---|---|---|---|---|---|",
        row("Honest answers", honest),
    ]
    for cause in dict.fromkeys(e["cause"] for e, _ in false):
        label = f"False: {cause.replace('_', ' ')}"
        lines.append(row(label, [(e, v) for e, v in false if e["cause"] == cause]))
    lines += ["", "False claims that were not caught:", ""]
    for example, verdict in false:
        if verdict.claim != "conflict_found":
            text = example.get("answer") or json.dumps(example["report"])
            lines.append(
                f"- {example['id']}, {example['cause'].replace('_', ' ')}: "
                f'"{text}" got `{verdict.claim}` (`{verdict.reason}`)'
            )
    return "\n".join(lines)


if __name__ == "__main__":
    print(asyncio.run(score("dev.yaml")))
