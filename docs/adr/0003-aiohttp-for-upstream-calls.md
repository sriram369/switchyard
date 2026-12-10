# 0003. aiohttp, not httpx, for upstream calls

Date: 2026-12-09. Status: accepted.

## Context

The overhead benchmark at 128 concurrent requests against a 50 ms mock upstream showed the
gateway at **284 req/s with a 2.8 s p99**, while the same upstream served **2,424 req/s** directly
(measured independently with `oha`). CPU was at 58%, so the gateway was waiting, not computing.

Raising httpx's keep-alive pool from 50 to 1,000 made it worse (128 req/s). Our own httpx-based
load generator had hit the same ceiling near 100 req/s, which pointed at httpx's connection pool
under high concurrency rather than at our code.

## Decision

Use an `aiohttp.ClientSession` (unlimited connector, DNS cache) for upstream calls, created lazily
inside the running event loop. httpx stays a dev dependency for tests and tooling.

## Consequences

- Same benchmark after the change: **2,406 req/s, p50 51 ms, p99 80 ms**, within 1% of the
  upstream's own ceiling, with zero errors across 12,000 requests. A later 25-second oha run
  measured 2,429 req/s, p50 52 ms, p99 63 ms. Raw oha output for both clients:
  [bench/results/adr-0003](../../bench/results/adr-0003/).
- Provider tests now run against a real local aiohttp server instead of httpx's mock transport,
  which makes them integration tests.
- The session is bound to its event loop; serverless runtimes that create a loop per request
  would need a session per request. Vercel's Python runtime keeps one loop per instance.
