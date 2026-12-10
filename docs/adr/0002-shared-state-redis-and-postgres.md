# 0002. Redis for cache and breakers, Postgres for the ledger

Date: 2026-12-09. Status: accepted.

## Context

The first version kept the cache, circuit breakers and cost ledger in process memory. On Vercel
each request can land on a different short-lived instance, so the cache hit rate collapses, every
cold instance re-learns about an outage by paying timeouts, and spend records vanish when an
instance is recycled.

## Decision

Three interfaces (`Cache`, `BreakerStore`, `Ledger`), each with a memory and a shared backend,
selected by `REDIS_URL` and `DATABASE_URL`:

- **Cache in Redis**: native TTL, sub-millisecond reads, and losing it is harmless.
- **Breakers in Redis**: three keys per target. `fails` is an `INCR` counter, `open` is a key whose
  `PX` expiry *is* the reset timer, and `probe` is a `SET NX` slot so exactly one instance probes.
  State is derived (open key present = OPEN; else fails >= threshold = HALF_OPEN), so no instance
  has to be awake to move a circuit from open to half-open.
- **Ledger in Postgres**: money needs durability and `GROUP BY`, not a cache. One row per request,
  aggregated at read time.

`state.require_shared: true` makes the process refuse to start without both, so a serverless
deploy can't silently fall back to per-instance memory.

Failure handling follows importance: a cache error is a miss; a breaker-store error allows the
call (a broken breaker must not block traffic); a ledger write error is logged and the response
is still returned.

## Consequences

- Measured cost (bench/results/overhead.json): at 32 concurrent requests, p50 goes from 54.0 ms
  (memory) to 55.1 ms (Redis + Postgres) against a 50 ms upstream; at 128 concurrent, throughput
  goes from 2,385 to 2,336 req/s. The ledger `INSERT` is on the request path; moving it to a queue
  would cut that, at the price of a second moving part.
- One algorithm, two backends: the breaker unit tests and the Redis tests assert the same
  behavior, including two "instances" sharing one Redis.
