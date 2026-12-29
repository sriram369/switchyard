"""Requests whose complete behaviour was recorded from the v0.1.0 release, before the claim check.

`test_claims_off.py` replays them and compares every byte. To record again from a release:

    git archive v0.1.0 src | tar -x -C /some/empty/dir
    PYTHONPATH=/some/empty/dir/src:tests python -m golden.cases > tests/golden/v0_1_0.json
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
from conftest import Harness, chat

import switchyard
from switchyard.app import create_app

TOOLS = [
    {
        "type": "function",
        "function": {"name": "send_email", "parameters": {"type": "object", "properties": {}}},
    }
]
FALSE_CLAIM = [
    {"role": "user", "content": "Email the receipt - naïve café ✓"},
    {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "send_email", "arguments": '{"to": "kim@example.com"}'},
            }
        ],
    },
    {"role": "tool", "tool_call_id": "call_1", "content": '{"error": "SMTP timeout"}'},
]
AGENT = {"model": "fast", "messages": FALSE_CLAIM, "tools": TOOLS, "tool_choice": "auto"}

# name, script for model m1, script for model m2, request bodies, extra request headers
CASES: list[tuple[str, list[Any], list[Any], list[dict[str, Any]], dict[str, str]]] = [
    ("plain", [], [], [chat()], {}),
    ("agent turn", [], [], [AGENT], {}),
    ("cache hit", [], [], [{**AGENT, "temperature": 0}] * 2, {}),
    ("cache bypass", [], [], [{**AGENT, "temperature": 0}] * 2, {"x-switchyard-cache": "bypass"}),
    ("retry", [503], [], [AGENT], {}),
    ("failover", [429, 429], [], [AGENT], {"x-switchyard-feature": "billing"}),
    ("all failed", [500, 500], [500, 500], [AGENT], {}),
    ("rejected", [400], [400], [AGENT], {}),
    ("several answers", [], [], [{**AGENT, "n": 2}], {}),
    ("auto route", [], [], [{**AGENT, "model": "auto"}], {}),
    ("unknown model", [], [], [{**AGENT, "model": "nope"}], {}),
    ("stream", [], [], [{**AGENT, "stream": True}], {}),
    ("not json schema", [], [], [{"model": "fast"}], {}),
    ("bad cache mode", [], [], [chat()], {"x-switchyard-cache": "sometimes"}),
]


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def _without_time(line: str) -> dict[str, Any]:
    fields: dict[str, Any] = json.loads(line)
    fields.pop("latency_ms", None)
    return fields


async def run_cases(extra_headers: dict[str, str]) -> dict[str, Any]:
    access = logging.getLogger("switchyard.access")
    level = access.level
    recorded: dict[str, Any] = {}
    for name, m1, m2, bodies, headers in CASES:
        harness, lines = Harness(), _Lines()
        harness.a.script("m1", *m1)
        harness.b.script("m2", *m2)
        access.setLevel(logging.INFO)
        access.addHandler(lines)
        transport = httpx.ASGITransport(app=create_app(harness.config, harness.engine))
        responses = []
        try:
            async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
                for body in bodies:
                    response = await client.post(
                        "/v1/chat/completions",
                        json=body,
                        headers={"x-request-id": "golden", **headers, **extra_headers},
                    )
                    responses.append(
                        {
                            "status": response.status_code,
                            "headers": [
                                [k.decode(), v.decode("latin-1")] for k, v in response.headers.raw
                            ],
                            "body": response.text,
                        }
                    )
        finally:
            access.removeHandler(lines)
            access.setLevel(level)
        recorded[name] = {
            "responses": responses,
            "upstream": [[model, payload] for model, payload, _ in harness.a.calls]
            + [[model, payload] for model, payload, _ in harness.b.calls],
            "cache_keys": list(harness.cache._entries),
            "access_log": [_without_time(line) for line in lines.lines],
        }
    return recorded


if __name__ == "__main__":
    import sys

    print(f"recording from {switchyard.__file__}", file=sys.stderr)
    print(json.dumps(asyncio.run(run_cases({})), indent=1))
