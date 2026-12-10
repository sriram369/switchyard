"""Load generator for an OpenAI-compatible endpoint.

Uses aiohttp: httpx's connection pool saturated near 100 req/s at 128 workers on this machine
while oha (Rust) pushed 2,400 req/s at the same upstream, so httpx measured itself, not us.

Two modes:
  closed loop (--concurrency): N workers send back to back; measures latency and max throughput.
  open loop (--rate): requests start on a fixed schedule whether or not earlier ones finished,
    so a stalled server shows up as latency instead of hiding behind fewer requests sent
    (no coordinated omission). Used for the chaos runs.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import asdict, dataclass
from typing import Any

import aiohttp


@dataclass
class Sample:
    start_s: float  # Seconds since the run began.
    latency_ms: float
    status: int  # 0 for a client-side failure (connection error, client timeout).
    request_id: str
    target: str
    cache: str
    prompt: str = ""


def zipf_weights(n: int, s: float = 1.0) -> list[float]:
    return [1 / (rank**s) for rank in range(1, n + 1)]


def prompt_for(i: int, distinct: int | None, rng: random.Random) -> str:
    if distinct is None:
        return f"request {i}: summarize the quarterly report in one line"
    # Zipf(s=1) popularity, the standard model for request traffic: rank k is 1/k as common as
    # the most popular prompt, so there is a long tail of rare prompts that never hit.
    k = rng.choices(range(distinct), weights=_weights(distinct))[0]
    return f"classify ticket template {k}: billing, bug, or feature request?"


_WEIGHTS: dict[int, list[float]] = {}


def _weights(n: int) -> list[float]:
    if n not in _WEIGHTS:
        _WEIGHTS[n] = zipf_weights(n)
    return _WEIGHTS[n]


async def _one(
    client: aiohttp.ClientSession,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    t0: float,
    rid: str,
    scheduled: float | None = None,
) -> Sample:
    # Open loop: latency counts from when the request was due, not when the client got to it,
    # so a backed-up client can't hide queueing delay (coordinated omission).
    started = scheduled if scheduled is not None else time.perf_counter()
    try:
        async with client.post(url, json=body, headers={**headers, "x-request-id": rid}) as r:
            await r.read()
            status = r.status
            target = r.headers.get("x-switchyard-target", "")
            cache = r.headers.get("x-switchyard-cache", "")
    except (aiohttp.ClientError, TimeoutError):
        status, target, cache = 0, "", ""
    done = time.perf_counter()
    prompt = str(body["messages"][-1]["content"])
    return Sample(started - t0, (done - started) * 1000, status, rid, target, cache, prompt)


async def run(
    url: str,
    *,
    total: int | None = None,
    concurrency: int | None = None,
    rate: float | None = None,
    duration_s: float | None = None,
    key: str | None = None,
    model: str = "fast",
    temperature: float | None = None,
    distinct_prompts: int | None = None,
    client_timeout_s: float = 30.0,
    seed: int = 0,
    label: str = "req",
) -> list[Sample]:
    rng = random.Random(seed)
    headers = {"Authorization": f"Bearer {key}"} if key else {}

    def body(i: int) -> dict[str, Any]:
        b: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt_for(i, distinct_prompts, rng)}],
        }
        if temperature is not None:
            b["temperature"] = temperature
        return b

    connector = aiohttp.TCPConnector(limit=0, force_close=False)
    timeout = aiohttp.ClientTimeout(total=client_timeout_s)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as client:
        t0 = time.perf_counter()
        if concurrency is not None:
            assert total is not None
            counter = iter(range(total))
            samples: list[Sample] = []

            async def worker() -> None:
                for i in counter:
                    samples.append(
                        await _one(client, url, headers, body(i), t0, f"{label}-{i:06d}")
                    )

            await asyncio.gather(*(worker() for _ in range(concurrency)))
            return samples

        assert rate is not None and duration_s is not None
        tasks = []
        n = int(rate * duration_s)
        for i in range(n):
            due = t0 + i / rate
            # Always yield, even when behind schedule, so started requests keep making progress.
            await asyncio.sleep(max(0.0, due - time.perf_counter()))
            rid = f"{label}-{i:06d}"
            tasks.append(asyncio.create_task(_one(client, url, headers, body(i), t0, rid, due)))
        return list(await asyncio.gather(*tasks))


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(p / 100 * len(ordered) + 0.5) - 1))
    return ordered[index]


def summarize(samples: list[Sample], wall_s: float | None = None) -> dict[str, Any]:
    ok = [s.latency_ms for s in samples if s.status == 200]
    span = wall_s or (max(s.start_s + s.latency_ms / 1000 for s in samples) if samples else 0)
    return {
        "requests": len(samples),
        "ok": len(ok),
        "error_rate": round(1 - len(ok) / len(samples), 5) if samples else 0,
        "throughput_rps": round(len(samples) / span, 1) if span else 0,
        "p50_ms": round(percentile(ok, 50), 2),
        "p95_ms": round(percentile(ok, 95), 2),
        "p99_ms": round(percentile(ok, 99), 2),
        "max_ms": round(max(ok), 2) if ok else None,
    }


def timeline(samples: list[Sample], bucket_s: float = 1.0) -> list[dict[str, Any]]:
    """Per-second view for charts: requests, errors, p50/p99 and which target served them."""
    buckets: dict[int, list[Sample]] = {}
    for s in samples:
        buckets.setdefault(int(s.start_s // bucket_s), []).append(s)
    rows = []
    for b in sorted(buckets):
        group = buckets[b]
        ok = [s.latency_ms for s in group if s.status == 200]
        targets: dict[str, int] = {}
        for s in group:
            if s.status == 200:
                targets[s.target] = targets.get(s.target, 0) + 1
        rows.append(
            {
                "t": round(b * bucket_s, 1),
                "requests": len(group),
                "errors": len(group) - len(ok),
                "p50_ms": round(percentile(ok, 50), 1) if ok else None,
                "p99_ms": round(percentile(ok, 99), 1) if ok else None,
                "targets": targets,
            }
        )
    return rows


def dump(path: str, data: dict[str, Any]) -> None:
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


__all__ = ["Sample", "asdict", "dump", "run", "summarize", "timeline"]
