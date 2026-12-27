# 0006. Protecting a public demo that spends real money

Date: 2026-12-09. Status: superseded by [0007](0007-no-hosted-demo.md); the demo and its code are removed.

## Context

The website lets anonymous visitors send real requests through the deployed gateway, which spends
from a real OpenRouter key. A demo that only shows canned responses would prove nothing.

## Decision

`POST /demo/chat` runs the real engine with layered limits, cheapest check first:

1. Prompt length (500 characters) and `max_tokens` caps bound the cost of one request.
2. Per-IP (6/min) and global (60/min) fixed-window limits in Redis, shared by every instance.
3. A daily spend cap ($1), checked before each call and charged with the provider-billed cost
   after. Concurrent requests can overshoot by at most the in-flight count times one request.
4. The OpenRouter key's own monthly limit, outside this code, as the last backstop.

"Simulate outage" is fault injection in the engine: the primary target fails with a 503 on every
attempt, so the real retry, backoff and failover code runs. Injected failures never touch the
shared breaker state, so one visitor can't open a circuit for everyone.

The same counters back `auth.client_limits`: a per-minute rate and a daily budget for a named
client key, for when another site's demo calls the gateway with its own key (ClaimBench uses
`claimbench-demo` with a $0.50 daily cap). Over the limit the client gets 429
`client_rate_limited` or `client_budget_exhausted` and can fall back to a recording.

## Consequences

- The demo shows real routing, caching, failover and cost, not a recording.
- With shared state, the worst case is about $1 a day plus a small overshoot. The hosted demo
  runs without shared state, where every limit is per instance: see DESIGN.md section 5.2 for
  the guarantee that holds there (a $0.25 admission threshold per instance per day, at most about
  $0.33 with requests in flight, and the OpenRouter key's limit as the global stop).
- IP limits trust the first `X-Forwarded-For` entry, which Vercel sets and overwrites. Behind a
  proxy that passes client values through, this would need changing.
