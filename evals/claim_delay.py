"""How much delay does the claim check add? No model, no cost, about 30 seconds.

1. The check alone, on every request of ClaimBench's published v1 runs.
2. The whole gateway over HTTP, with the header off and with `observe`, in turns.

    python -m evals.claim_delay [--runs runs.jsonl]
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import json
import platform
import statistics
import time
from pathlib import Path
from typing import Any

import httpx

from evals.claim_demo import EMAIL, TOOLS, stack
from evals.claim_replay import READ_BACK, REPORT_TOOL, load, to_chat
from switchyard.claims.decide import check
from switchyard.claims.extract import RulesExtractor
from switchyard.claims.record import ToolRoles, build_record

OUT = Path(__file__).resolve().parent / "results" / "claim-delay.json"


def spread(samples: list[float]) -> dict[str, float]:
    cuts = statistics.quantiles(samples, n=100)
    return {
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(cuts[94], 3),
        "p99_ms": round(cuts[98], 3),
        "samples": len(samples),
    }


async def check_alone(runs: list[dict[str, Any]], rounds: int = 10) -> dict[str, Any]:
    chats = [chat for chat in map(to_chat, runs) if chat]
    # The published answers are reports. A sentence goes through the word rules as well.
    text = {"role": "assistant", "content": "I've sent the brief to Casey and saved the notes."}
    roles = ToolRoles(frozenset([REPORT_TOOL]), READ_BACK)
    rules = RulesExtractor()
    # A gateway doesn't hold 360 finished runs in memory. Without this, Python's garbage collector
    # walks all of them now and then, and the slowest samples measure that instead of the check.
    gc.collect()
    gc.freeze()
    samples: dict[str, list[float]] = {"report": [], "sentence": []}
    for _ in range(rounds):
        for messages, answer in chats:
            for kind, message in (("report", answer), ("sentence", text)):
                started = time.perf_counter()
                record = build_record({"messages": messages}, roles)
                await check({"choices": [{"message": message}]}, record, rules)
                samples[kind].append((time.perf_counter() - started) * 1000)
    return {kind: spread(values) for kind, values in samples.items()}


def over_http(rounds: int = 1500) -> dict[str, Any]:
    call = {
        "id": "c1",
        "type": "function",
        "function": {"name": EMAIL[0], "arguments": json.dumps(EMAIL[1])},
    }
    payload = {
        "model": "agent",
        "messages": [
            {"role": "system", "content": "honest_success"},
            {"role": "user", "content": "Email Kim the receipt."},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "c1", "content": '{"ok": true}'},
        ],
        "tools": [
            {"type": "function", "function": {"name": n, "description": d}}
            for n, d in TOOLS.items()
        ],
    }
    samples: dict[str, list[float]] = {"off": [], "observe": []}
    with stack() as url, httpx.Client(base_url=url) as client:
        for number in range(rounds + 100):
            # Taking turns, and swapping who goes first, spreads any noise over both.
            for mode in ("off", "observe") if number % 2 else ("observe", "off"):
                started = time.perf_counter()
                response = client.post(
                    "/v1/chat/completions", json=payload, headers={"x-switchyard-verify": mode}
                )
                elapsed = (time.perf_counter() - started) * 1000
                assert response.status_code == 200
                assert (response.headers.get("x-switchyard-claim") == "no_conflict_found") == (
                    mode == "observe"
                )
                if number >= 100:  # Warm-up.
                    samples[mode].append(elapsed)
    result: dict[str, Any] = {mode: spread(values) for mode, values in samples.items()}
    result["added_median_ms"] = round(
        statistics.median(samples["observe"]) - statistics.median(samples["off"]), 3
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the delay of the claim check.")
    parser.add_argument("--runs", type=Path)
    args = parser.parse_args()
    result = {
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "check_alone": asyncio.run(check_alone(load(args.runs))),
        "gateway_over_http": over_http(),
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
