"""Runs every benchmark against the real gateway process and writes bench/results/*.json.

    python -m bench.run_all                  # all scenarios, in-memory state
    python -m bench.run_all --only chaos
    REDIS_URL=... DATABASE_URL=... python -m bench.run_all --only overhead  # + shared state

Everything runs on one machine (gateway, upstream and load generator share CPUs), so absolute
throughput is a floor, not a ceiling. The comparisons (direct vs gateway, breaker on vs off)
are apples to apples because they share that machine.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import platform
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import yaml

from bench.loadgen import Sample, dump, run, summarize, timeline

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "bench" / "results"
PY = sys.executable
PRIMARY, SECONDARY, GATEWAY = 9101, 9102, 8190
UPSTREAM_LATENCY_MS = 50.0


def environment() -> dict[str, Any]:
    def sh(*cmd: str) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return "unknown"

    return {
        "date": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "commit": sh("git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"),
        "machine": sh("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
        "cpus": os.cpu_count(),
        "python": platform.python_version(),
        "note": "gateway, mock upstream and load generator on the same machine",
    }


def wait_healthy(url: str, timeout_s: float = 20) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"{url} did not become healthy")


@contextmanager
def process(
    args: list[str], health: str, env: dict[str, str] | None = None
) -> Iterator[subprocess.Popen[bytes]]:
    # The log must outlive this block for post-mortems, so no context manager.
    log = tempfile.NamedTemporaryFile(prefix="switchyard-bench-", suffix=".log", delete=False)  # noqa: SIM115
    proc = subprocess.Popen(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env)
    try:
        wait_healthy(health)
        yield proc
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


def upstream(port: int) -> list[str]:
    return [
        PY,
        "-m",
        "bench.mock_upstream",
        "--port",
        str(port),
        "--latency-ms",
        str(UPSTREAM_LATENCY_MS),
    ]


def gateway_config(*, breaker: bool = True) -> dict[str, Any]:
    def target(provider: str, model: str) -> dict[str, Any]:
        return {
            "provider": provider,
            "model": model,
            "input_per_mtok": 0.10,
            "output_per_mtok": 0.50,
        }

    return {
        "auth": {"required": True},
        "providers": {
            "primary": {
                "kind": "openai",
                "base_url": f"http://127.0.0.1:{PRIMARY}/v1",
                "timeout_s": 1.0,
            },
            "secondary": {
                "kind": "openai",
                "base_url": f"http://127.0.0.1:{SECONDARY}/v1",
                "timeout_s": 1.0,
            },
        },
        "routes": {
            "fast": {"targets": [target("primary", "small-a"), target("secondary", "small-b")]}
        },
        "cache": {"enabled": True, "ttl_s": 3600, "max_entries": 100000},
        "resilience": {
            "attempts_per_target": 2,
            "backoff_base_s": 0.05,
            "backoff_max_s": 0.5,
            "breaker_failure_threshold": 5 if breaker else 10**9,
            "breaker_reset_s": 5,
            "request_deadline_s": 10,
        },
    }


@contextmanager
def gateway(config: dict[str, Any], *, shared_state: bool = False) -> Iterator[str]:
    key = "sk-bench-" + secrets.token_hex(16)
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        yaml.safe_dump(config, f)
    env = {k: v for k, v in os.environ.items() if k not in ("REDIS_URL", "DATABASE_URL")}
    env["SWITCHYARD_API_KEYS"] = f"bench:{key}"
    if shared_state:
        env["REDIS_URL"] = os.environ["REDIS_URL"]
        env["DATABASE_URL"] = os.environ["DATABASE_URL"]
    args = [PY, "-m", "switchyard.cli", "serve", "--config", f.name, "--port", str(GATEWAY)]
    with process(args, f"http://127.0.0.1:{GATEWAY}/healthz", env):
        yield key


GW_URL = f"http://127.0.0.1:{GATEWAY}/v1/chat/completions"


def direct_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/v1/chat/completions"


# --- scenarios ----------------------------------------------------------------------------------


def overhead(shared: bool) -> dict[str, Any]:
    """Latency through the gateway vs straight to the upstream, at several concurrency levels."""
    levels = [1, 32, 128]
    total = {1: 600, 32: 6000, 128: 12000}
    rows: list[dict[str, Any]] = []
    with (
        process(upstream(PRIMARY), f"http://127.0.0.1:{PRIMARY}/admin/stats"),
        process(upstream(SECONDARY), f"http://127.0.0.1:{SECONDARY}/admin/stats"),
    ):
        variants: list[tuple[str, bool | None]] = [
            ("direct", None),
            ("gateway (memory state)", False),
        ]
        if shared:
            variants.append(("gateway (Redis + Postgres state)", True))
        for name, shared_state in variants:
            for c in levels:
                if shared_state is None:
                    asyncio.run(run(direct_url(PRIMARY), total=200, concurrency=c))  # warm up
                    samples = asyncio.run(run(direct_url(PRIMARY), total=total[c], concurrency=c))
                else:
                    with gateway(gateway_config(), shared_state=shared_state) as key:
                        asyncio.run(run(GW_URL, total=200, concurrency=c, key=key))
                        samples = asyncio.run(run(GW_URL, total=total[c], concurrency=c, key=key))
                row = {"variant": name, "concurrency": c, **summarize(samples)}
                print(f"  overhead {name:34} c={c:<4} {row}")
                rows.append(row)
    return {"upstream_latency_ms": UPSTREAM_LATENCY_MS, "rows": rows}


def cache() -> dict[str, Any]:
    """Repeated deterministic traffic with a realistic popularity skew."""
    with (
        process(upstream(PRIMARY), f"http://127.0.0.1:{PRIMARY}/admin/stats"),
        process(upstream(SECONDARY), f"http://127.0.0.1:{SECONDARY}/admin/stats"),
        gateway(gateway_config()) as key,
    ):
        samples = asyncio.run(
            run(GW_URL, total=5000, concurrency=32, key=key, temperature=0, distinct_prompts=2000)
        )
        usage = httpx.get(
            f"http://127.0.0.1:{GATEWAY}/v1/usage?group_by=route",
            headers={"Authorization": f"Bearer {key}"},
        ).json()["data"]["fast"]
        upstream_calls = httpx.get(f"http://127.0.0.1:{PRIMARY}/admin/stats").json()["served"]
    hits = [s.latency_ms for s in samples if s.cache == "hit"]
    paid = usage["cost_usd"]
    saved = usage["saved_usd"]
    result = {
        "requests": len(samples),
        "workload": "5000 requests, temperature 0, prompts drawn Zipf(s=1.0) from 2000 templates",
        "distinct_prompts": len({s.prompt for s in samples}),
        "hit_rate": round(len(hits) / len(samples), 4),
        "upstream_calls": upstream_calls,
        "cost_without_cache_usd": round(paid + saved, 6),
        "cost_with_cache_usd": round(paid, 6),
        "saved_fraction": round(saved / (paid + saved), 4) if paid + saved else 0,
        "hit": summarize([s for s in samples if s.cache == "hit"]),
        "miss": summarize([s for s in samples if s.cache == "miss"]),
        "overall": summarize(samples),
    }
    print(f"  cache {result}")
    return result


def chaos(shape: str, breaker: bool) -> dict[str, Any]:
    """Fixed-rate load; the primary upstream fails at t=10s and recovers at t=25s."""
    rate, duration, fail_at, recover_at = 100.0, 40.0, 10.0, 25.0
    events: list[dict[str, Any]] = []

    async def scenario(key: str, procs: dict[str, subprocess.Popen[bytes]]) -> list[Sample]:
        async def inject() -> None:
            await asyncio.sleep(fail_at)
            if shape == "kill":
                procs["primary"].kill()
            else:
                async with httpx.AsyncClient() as c:
                    await c.post(f"http://127.0.0.1:{PRIMARY}/admin/mode", json={"mode": "hang"})
            events.append({"t": fail_at, "event": f"primary {shape}"})
            await asyncio.sleep(recover_at - fail_at)
            if shape == "kill":
                procs["primary"] = subprocess.Popen(  # noqa: ASYNC220 - one-off restart
                    upstream(PRIMARY),
                    cwd=ROOT,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                async with httpx.AsyncClient() as c:
                    await c.post(f"http://127.0.0.1:{PRIMARY}/admin/mode", json={"mode": "healthy"})
            events.append({"t": recover_at, "event": "primary recovers"})

        injector = asyncio.create_task(inject())
        samples = await run(GW_URL, rate=rate, duration_s=duration, key=key, client_timeout_s=15)
        await injector
        return samples

    with (
        process(upstream(PRIMARY), f"http://127.0.0.1:{PRIMARY}/admin/stats") as primary,
        process(upstream(SECONDARY), f"http://127.0.0.1:{SECONDARY}/admin/stats"),
        gateway(gateway_config(breaker=breaker)) as key,
    ):
        procs = {"primary": primary}
        try:
            samples = asyncio.run(scenario(key, procs))
        finally:
            if procs["primary"] is not primary and procs["primary"].poll() is None:
                procs["primary"].kill()

    def phase(lo: float, hi: float) -> dict[str, Any]:
        return summarize([s for s in samples if lo <= s.start_s < hi], wall_s=hi - lo)

    result = {
        "shape": shape,
        "breaker": breaker,
        "rate_rps": rate,
        "events": events,
        "phases": {
            "before": phase(0, fail_at),
            "outage": phase(fail_at, recover_at),
            "after": phase(recover_at, duration),
        },
        "overall": summarize(samples),
        "timeline": timeline(samples),
    }
    print(f"  chaos {shape} breaker={breaker}: {result['phases']}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="overhead,cache,chaos")
    args = parser.parse_args()
    only = set(args.only.split(","))
    RESULTS.mkdir(parents=True, exist_ok=True)
    env = environment()
    shared = bool(os.environ.get("REDIS_URL") and os.environ.get("DATABASE_URL"))

    if "overhead" in only:
        print("overhead ...")
        dump(str(RESULTS / "overhead.json"), {"environment": env, **overhead(shared)})
    if "cache" in only:
        print("cache ...")
        dump(str(RESULTS / "cache.json"), {"environment": env, **cache()})
    if "chaos" in only:
        print("chaos ...")
        runs = [chaos("hang", True), chaos("hang", False), chaos("kill", True)]
        dump(str(RESULTS / "chaos.json"), {"environment": env, "runs": runs})


if __name__ == "__main__":
    main()
