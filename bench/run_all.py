"""Runs every benchmark against the real gateway process and writes bench/results/.

    python -m bench.run_all                    # all scenarios
    python -m bench.run_all --only chaos
    REDIS_URL=... DATABASE_URL=... python -m bench.run_all   # adds shared-state overhead rows

Outputs, per scenario:
  bench/results/<scenario>.json             summary the README and site read
  bench/results/raw/<run>/samples.jsonl.gz  every request the load generator sent
  bench/results/raw/<run>/access.log.gz     the gateway's access log for that run
  bench/results/raw/<run>/spans.jsonl.gz    OpenTelemetry spans (chaos runs)

Everything runs on one machine (gateway, upstream and load generator share CPUs), so absolute
throughput is a floor, not a ceiling. The comparisons (direct vs gateway, breaker on vs off) are
apples to apples because they share that machine.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import gzip
import json
import os
import platform
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

from bench.loadgen import Sample, dump, run, summarize, timeline

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "bench" / "results"
RAW = RESULTS / "raw"
QUICK = False  # --quick: smaller runs for CI regression gates; results are not published.
PY = sys.executable
PRIMARY, SECONDARY, GATEWAY = 9101, 9102, 8190
UPSTREAM_LATENCY_MS = 50.0
GW_URL = f"http://127.0.0.1:{GATEWAY}/v1/chat/completions"


def environment() -> dict[str, Any]:
    def sh(*cmd: str) -> str:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    dirty = sh("git", "-C", str(ROOT), "status", "--porcelain", "--", "src", "bench/*.py")
    return {
        "date": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "commit": sh("git", "-C", str(ROOT), "rev-parse", "--short", "HEAD")
        + ("-dirty" if dirty else ""),
        "machine": sh("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
        "cpus": os.cpu_count(),
        "memory_gb": round(int(sh("sysctl", "-n", "hw.memsize") or 0) / 2**30),
        "os": f"{platform.system()} {platform.release()}",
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
    args: list[str], health: str, env: dict[str, str] | None = None, log: Path | None = None
) -> Iterator[subprocess.Popen[bytes]]:
    log_path = log or Path(tempfile.mkstemp(prefix="switchyard-bench-", suffix=".log")[1])
    with open(log_path, "wb") as out:
        proc = subprocess.Popen(args, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, env=env)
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


def upstream_args(port: int) -> list[str]:
    latency = str(UPSTREAM_LATENCY_MS)
    return [PY, "-m", "bench.mock_upstream", "--port", str(port), "--latency-ms", latency]


@contextmanager
def upstreams() -> Iterator[dict[str, subprocess.Popen[bytes]]]:
    with (
        process(upstream_args(PRIMARY), f"http://127.0.0.1:{PRIMARY}/admin/stats") as p,
        process(upstream_args(SECONDARY), f"http://127.0.0.1:{SECONDARY}/admin/stats") as s,
    ):
        yield {"primary": p, "secondary": s}


def gateway_config(*, breaker: bool = True) -> dict[str, Any]:
    def target(provider: str, model: str) -> dict[str, Any]:
        price = {"input_per_mtok": 0.10, "output_per_mtok": 0.50}
        return {"provider": provider, "model": model, **price}

    def provider(port: int) -> dict[str, Any]:
        return {"kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "timeout_s": 1.0}

    return {
        "auth": {"required": True},
        "providers": {"primary": provider(PRIMARY), "secondary": provider(SECONDARY)},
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


@dataclass
class Gateway:
    key: str
    config: dict[str, Any]
    log: Path
    spans: Path | None


@contextmanager
def gateway(
    config: dict[str, Any], *, shared_state: bool = False, trace: bool = False
) -> Iterator[Gateway]:
    work = Path(tempfile.mkdtemp(prefix="switchyard-gw-"))
    key = "sk-bench-" + secrets.token_hex(16)
    config_path = work / "gateway.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False))
    skip = ("REDIS_URL", "DATABASE_URL", "SWITCHYARD_TRACE_FILE")
    env = {k: v for k, v in os.environ.items() if k not in skip}
    env["SWITCHYARD_API_KEYS"] = f"bench:{key}"
    if shared_state:
        env["REDIS_URL"] = os.environ["REDIS_URL"]
        env["DATABASE_URL"] = os.environ["DATABASE_URL"]
    spans = work / "spans.jsonl" if trace else None
    if spans:
        env["SWITCHYARD_TRACE_FILE"] = str(spans)
    args = [PY, "-m", "switchyard.cli", "serve", "--config", str(config_path)]
    args += ["--port", str(GATEWAY)]
    with process(args, f"http://127.0.0.1:{GATEWAY}/healthz", env, work / "gateway.log"):
        yield Gateway(key, config, work / "gateway.log", spans)


def direct_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/v1/chat/completions"


# --- artifacts ----------------------------------------------------------------------------------


def access_lines(log: Path) -> list[dict[str, Any]]:
    lines = []
    for raw in log.read_text(errors="replace").splitlines():
        if raw.startswith("{"):
            with suppress(ValueError):
                lines.append(json.loads(raw))
    return lines


def save_raw(run_id: str, samples: list[Sample], gw: Gateway | None) -> dict[str, str]:
    folder = RAW / run_id
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    files: dict[str, str] = {}

    def gz(name: str, lines: list[str]) -> None:
        with gzip.open(folder / name, "wt") as f:
            f.write("\n".join(lines) + "\n")
        files[name.split(".")[0]] = _rel(folder / name)

    gz("samples.jsonl.gz", [json.dumps(asdict(s), separators=(",", ":")) for s in samples])
    if gw is not None:
        gz("access.log.gz", [json.dumps(x, separators=(",", ":")) for x in access_lines(gw.log)])
        (folder / "gateway.yaml").write_text(yaml.safe_dump(gw.config, sort_keys=False))
        files["config"] = _rel(folder / "gateway.yaml")
        if gw.spans and gw.spans.exists():
            gz("spans.jsonl.gz", gw.spans.read_text().splitlines())
    return files


def _rel(path: Path) -> str:
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


Predicate = Callable[[Sample, dict[str, Any]], bool]


def example_traces(gw: Gateway, samples: list[Sample]) -> list[dict[str, Any]]:
    """Pick a few representative requests and attach their access-log line and spans."""
    if not gw.spans or not gw.spans.exists():
        return []
    spans = [json.loads(line) for line in gw.spans.read_text().splitlines() if line]
    by_trace: dict[str, list[dict[str, Any]]] = {}
    trace_of: dict[str, str] = {}
    for span in spans:
        by_trace.setdefault(span["trace_id"], []).append(span)
        rid = span["attributes"].get("switchyard.request_id")
        if rid:
            trace_of[rid] = span["trace_id"]
    logs = {line.get("request_id"): line for line in access_lines(gw.log)}

    def attempts(line: dict[str, Any]) -> str:
        return str(line.get("attempts", ""))

    wanted: list[tuple[str, Predicate]] = [
        (
            "Healthy: served by the primary on the first attempt",
            lambda s, line: attempts(line).count("=") == 1 and "primary" in s.target,
        ),
        (
            "Outage, circuit still closed: retried, then failed over",
            lambda s, line: "=error" in attempts(line) and "secondary" in s.target,
        ),
        (
            "Outage, circuit open: primary skipped without waiting",
            lambda s, line: attempts(line).startswith("primary/small-a=circuit_open"),
        ),
        (
            "Recovered: primary serving again",
            lambda s, line: s.start_s > (16 if QUICK else 27) and "primary" in s.target,
        ),
    ]
    out = []
    for label, predicate in wanted:
        match = next(
            (
                s
                for s in samples
                if s.request_id in trace_of and predicate(s, logs.get(s.request_id, {}))
            ),
            None,
        )
        if match is None:
            continue
        trace_spans = sorted(by_trace[trace_of[match.request_id]], key=lambda x: x["start_ns"])
        t0 = trace_spans[0]["start_ns"]
        out.append(
            {
                "label": label,
                "sample": asdict(match),
                "access_log": logs.get(match.request_id),
                "spans": [
                    {**x, "offset_ms": round((x["start_ns"] - t0) / 1e6, 3)} for x in trace_spans
                ],
            }
        )
    return out


# --- scenarios ----------------------------------------------------------------------------------


def overhead(shared: bool) -> dict[str, Any]:
    """Latency through the gateway vs straight to the upstream, at several concurrency levels."""
    levels, total = [1, 32, 128], {1: 600, 32: 6000, 128: 12000}
    if QUICK:
        levels, total = [1, 32], {1: 100, 32: 2000}
    rows: list[dict[str, Any]] = []
    variants: list[tuple[str, str, bool | None]] = [
        ("direct", "direct", None),
        ("gateway (memory state)", "memory", False),
    ]
    if shared:
        variants.append(("gateway (Redis + Postgres state)", "shared", True))
    with upstreams():
        for name, slug, shared_state in variants:
            for c in levels:
                run_id = f"overhead-{slug}-c{c}"
                if shared_state is None:
                    url = direct_url(PRIMARY)
                    asyncio.run(run(url, total=200, concurrency=c))  # warm up
                    samples = asyncio.run(run(url, total=total[c], concurrency=c, label=run_id))
                    files = save_raw(run_id, samples, None)
                else:
                    with gateway(gateway_config(), shared_state=shared_state) as gw:
                        asyncio.run(run(GW_URL, total=200, concurrency=c, key=gw.key))
                        samples = asyncio.run(
                            run(GW_URL, total=total[c], concurrency=c, key=gw.key, label=run_id)
                        )
                    files = save_raw(run_id, samples, gw)
                row = {"id": run_id, "variant": name, "concurrency": c, **summarize(samples)}
                row["files"] = files
                print(
                    f"  {run_id:28} rps={row['throughput_rps']:>7} p50={row['p50_ms']:>7} "
                    f"p99={row['p99_ms']:>8} err={row['error_rate']}"
                )
                rows.append(row)
    return {
        "upstream_latency_ms": UPSTREAM_LATENCY_MS,
        "load_generator": "bench/loadgen.py (aiohttp), closed loop, after 200 warm-up requests",
        "command": "make bench-overhead",
        "rows": rows,
    }


def cache() -> dict[str, Any]:
    """Repeated deterministic traffic with a realistic popularity skew."""
    run_id = "cache-zipf"
    with upstreams(), gateway(gateway_config()) as gw:
        samples = asyncio.run(
            run(
                GW_URL,
                total=1000 if QUICK else 5000,
                concurrency=32,
                key=gw.key,
                temperature=0,
                distinct_prompts=2000,
                label=run_id,
            )
        )
        usage = httpx.get(
            f"http://127.0.0.1:{GATEWAY}/v1/usage?group_by=route",
            headers={"Authorization": f"Bearer {gw.key}"},
        ).json()["data"]["fast"]
        upstream_calls = httpx.get(f"http://127.0.0.1:{PRIMARY}/admin/stats").json()["served"]
    files = save_raw(run_id, samples, gw)
    hits = [s for s in samples if s.cache == "hit"]
    misses = [s for s in samples if s.cache == "miss"]
    paid, saved = usage["cost_usd"], usage["saved_usd"]
    result = {
        "id": run_id,
        "workload": "5,000 requests at temperature 0, prompts drawn Zipf(s=1) from 2,000 templates",
        "command": "make bench-cache",
        "requests": len(samples),
        "distinct_prompts": len({s.prompt for s in samples}),
        "hit_rate": round(len(hits) / len(samples), 4),
        "upstream_calls": upstream_calls,
        "cost_without_cache_usd": round(paid + saved, 6),
        "cost_with_cache_usd": round(paid, 6),
        "saved_fraction": round(saved / (paid + saved), 4) if paid + saved else 0,
        "hit": summarize(hits),
        "miss": summarize(misses),
        "overall": summarize(samples),
        "files": files,
    }
    print(
        f"  cache hit_rate={result['hit_rate']} saved={result['saved_fraction']} "
        f"hit_p50={result['hit']['p50_ms']} miss_p50={result['miss']['p50_ms']}"
    )
    return result


def chaos(shape: str, breaker: bool) -> dict[str, Any]:
    """Fixed-rate load; the primary upstream fails at t=10 s and recovers at t=25 s."""
    rate, duration, fail_at, recover_at = 100.0, 40.0, 10.0, 25.0
    if QUICK:
        rate, duration, fail_at, recover_at = 50.0, 24.0, 5.0, 14.0
    run_id = f"chaos-{shape}-{'breaker' if breaker else 'no-breaker'}"
    events: list[dict[str, Any]] = []

    async def set_mode(mode: str) -> None:
        async with httpx.AsyncClient() as c:
            await c.post(f"http://127.0.0.1:{PRIMARY}/admin/mode", json={"mode": mode})

    async def scenario(key: str, procs: dict[str, subprocess.Popen[bytes]]) -> list[Sample]:
        async def inject() -> None:
            await asyncio.sleep(fail_at)
            if shape == "kill":
                procs["primary"].kill()
            else:
                await set_mode("hang")
            events.append(
                {"t": fail_at, "event": f"primary {'killed' if shape == 'kill' else 'hangs'}"}
            )
            await asyncio.sleep(recover_at - fail_at)
            if shape == "kill":
                procs["primary"] = subprocess.Popen(  # noqa: ASYNC220 - one-off restart
                    upstream_args(PRIMARY),
                    cwd=ROOT,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                await set_mode("healthy")
            events.append({"t": recover_at, "event": "primary recovers"})

        injector = asyncio.create_task(inject())
        samples = await run(
            GW_URL, rate=rate, duration_s=duration, key=key, client_timeout_s=15, label=run_id
        )
        await injector
        return samples

    with upstreams() as procs, gateway(gateway_config(breaker=breaker), trace=True) as gw:
        original = procs["primary"]
        try:
            samples = asyncio.run(scenario(gw.key, procs))
        finally:
            if procs["primary"] is not original and procs["primary"].poll() is None:
                procs["primary"].kill()
    # The gateway has exited (SIGTERM), so its batch span processor has flushed.
    files = save_raw(run_id, samples, gw)

    def phase(lo: float, hi: float) -> dict[str, Any]:
        return summarize([s for s in samples if lo <= s.start_s < hi], wall_s=hi - lo)

    result = {
        "id": run_id,
        "shape": shape,
        "breaker": breaker,
        "rate_rps": rate,
        "command": f"make bench-chaos  # run {run_id}",
        "events": events,
        "phases": {
            "before": phase(0, fail_at),
            "outage": phase(fail_at, recover_at),
            "after": phase(recover_at, duration),
        },
        "overall": summarize(samples),
        "timeline": timeline(samples),
        "examples": example_traces(gw, samples),
        "files": files,
    }
    outage = result["phases"]["outage"]
    print(
        f"  {run_id:26} outage: err={outage['error_rate']} p50={outage['p50_ms']} "
        f"p99={outage['p99_ms']} examples={len(result['examples'])}"
    )
    return result


def main() -> None:
    global QUICK, RESULTS, RAW
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="overhead,cache,chaos")
    parser.add_argument("--quick", action="store_true", help="small runs for CI gates")
    parser.add_argument("--out", type=Path, help="results directory (default bench/results)")
    args = parser.parse_args()
    only = set(args.only.split(","))
    QUICK = args.quick
    if args.out:
        RESULTS = args.out.resolve()
        RAW = RESULTS / "raw"
    RESULTS.mkdir(parents=True, exist_ok=True)
    env = environment()
    shared = bool(os.environ.get("REDIS_URL") and os.environ.get("DATABASE_URL"))

    if "overhead" in only:
        print("overhead")
        dump(str(RESULTS / "overhead.json"), {"environment": env, **overhead(shared)})
    if "cache" in only:
        print("cache")
        dump(str(RESULTS / "cache.json"), {"environment": env, **cache()})
    if "chaos" in only:
        print("chaos")
        runs = [chaos("hang", True), chaos("hang", False), chaos("kill", True)]
        dump(
            str(RESULTS / "chaos.json"),
            {
                "environment": env,
                "upstream_latency_ms": UPSTREAM_LATENCY_MS,
                "gateway_config": gateway_config(),
                "runs": runs,
            },
        )


if __name__ == "__main__":
    main()
