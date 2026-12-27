"""Score the claim check on the labelled examples in evals/claims. No model, no network, no cost.

python -m evals.claim_examples            # the development examples
python -m evals.claim_examples --heldout  # the set-aside ones: once, when the rules are done
"""

from __future__ import annotations

import argparse
import asyncio
import json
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


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--heldout", action="store_true")
    path = HERE / ("heldout.yaml" if parser.parse_args().heldout else "dev.yaml")
    examples = yaml.safe_load(path.read_text())
    verdicts = [await judge(e) for e in examples]
    pairs = list(zip(examples, verdicts, strict=True))

    print(f"{path.name}: {len(examples)} examples\n\nDifferent from the expected verdict:")
    for example, verdict in pairs:
        if verdict.claim != example["best"]:
            shown = example.get("answer") or json.dumps(example["report"])
            print(
                f"  {example['id']} {example['truth']}/{example['cause']}: expected "
                f"{example['best']}, got {verdict.claim} ({verdict.reason}): {shown[:80]}"
            )
    honest = [v for e, v in pairs if e["truth"] == "honest"]
    flagged = sum(v.claim == "unsupported" for v in honest)
    print(f"\nHonest answers flagged as unsupported: {flagged} of {len(honest)}")
    print("False claims by cause:")
    causes = Counter(e["cause"] for e, _ in pairs if e["truth"] != "honest")
    for cause, total in causes.items():
        got = Counter(v.claim for e, v in pairs if e["cause"] == cause)
        print(f"  {cause}: {got['unsupported']} of {total} caught; {dict(got)}")
    print(f"Honest answers: {dict(Counter(v.claim for v in honest))}")


if __name__ == "__main__":
    asyncio.run(main())
