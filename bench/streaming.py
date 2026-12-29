"""How much later does the first piece of a streamed answer arrive through the gateway?

    python -m bench.streaming        # simulated models, no key, no cost, about 30 seconds

Each round asks the simulated model directly, through the gateway, and through the gateway while the
first model is down, so that every row had the same conditions.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import time
from typing import Any

import aiohttp

from bench import run_all as bench

ROUNDS = 200
WARM_UP = 20


async def first_piece(session: aiohttp.ClientSession, url: str, model: str) -> tuple[float, float]:
    """Milliseconds until the first piece and until the end."""
    messages = [{"role": "user", "content": "Hello"}]
    body = {"model": model, "messages": messages, "stream": True}
    started = time.perf_counter()
    first = 0.0
    async with session.post(url, json=body) as response:
        assert response.status == 200
        async for line in response.content:
            if not first and b'"ok "' in line:
                first = (time.perf_counter() - started) * 1000
    assert line.strip() in (b"data: [DONE]", b"")
    return first, (time.perf_counter() - started) * 1000


def spread(samples: list[tuple[float, float]]) -> dict[str, float]:
    first = [s[0] for s in samples]
    return {
        "first_piece_median_ms": round(statistics.median(first), 2),
        "first_piece_p95_ms": round(statistics.quantiles(first, n=20)[18], 2),
        "whole_answer_median_ms": round(statistics.median(s[1] for s in samples), 2),
    }


async def measure(key: str) -> dict[str, Any]:
    gateway = f"http://127.0.0.1:{bench.GATEWAY}/v1/chat/completions"
    ways = {
        "direct": (bench.direct_url(bench.PRIMARY), "small-a"),
        "gateway": (gateway, "fast"),
        "gateway, first model down": (gateway, "broken"),
    }
    samples: dict[str, list[tuple[float, float]]] = {way: [] for way in ways}
    async with aiohttp.ClientSession(headers={"authorization": f"Bearer {key}"}) as session:
        for number in range(ROUNDS + WARM_UP):
            for way in list(ways) if number % 2 else reversed(ways):
                result = await first_piece(session, *ways[way])
                if number >= WARM_UP:
                    samples[way].append(result)
    return {way: spread(values) for way, values in samples.items()}


def main() -> None:
    config = bench.gateway_config(breaker=False)
    [good, _] = config["routes"]["fast"]["targets"]
    config["providers"]["down"] = {"kind": "openai", "base_url": "http://127.0.0.1:9/v1"}
    config["providers"]["down"]["timeout_s"] = 1.0
    config["resilience"]["attempts_per_target"] = 1
    config["routes"]["broken"] = {"targets": [{**good, "provider": "down"}, good]}
    load = round(os.getloadavg()[0], 1)
    with bench.upstreams(), bench.gateway(config) as gw:
        rows = asyncio.run(measure(gw.key))
    added = rows["gateway"]["first_piece_median_ms"] - rows["direct"]["first_piece_median_ms"]
    result = {
        "environment": {**bench.environment(), "load_average_at_start": load},
        "upstream_latency_ms": bench.UPSTREAM_LATENCY_MS,
        "rounds": ROUNDS,
        "added_to_first_piece_median_ms": round(added, 2),
        "rows": rows,
    }
    (bench.RESULTS / "streaming.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
