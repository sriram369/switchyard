# Benchmarks

Every number below comes from commands in this repo, run against the real gateway process. Raw
requests, access logs and OpenTelemetry traces for each run are in
[`bench/results/raw/`](../bench/results/raw/), and the [site](https://switchyard-llm.vercel.app) has
a drill-down page per run.

Measured 2026-12-10 on an Apple M4 (10 cores, 16 GB), all suites at commit
[`a22183e`](https://github.com/sriram369/switchyard/commit/a22183e). The gateway, a mock
upstream with a fixed 50 ms latency, and the load generator share the machine. Reproduce with
`make bench`.

## Overhead

| Concurrency | Direct to upstream | Gateway, memory state | Gateway, Redis + Postgres state |
|---|---|---|---|
| 1 | p50 53.1 ms · 19 req/s | p50 55.2 ms · 18 req/s | p50 57.2 ms · 18 req/s |
| 32 | p50 53.6 ms, p99 56.6 ms · 596 req/s | p50 54.0 ms, p99 63.9 ms · 590 req/s | p50 55.1 ms, p99 66.4 ms · 578 req/s |
| 128 | p50 52.9 ms, p99 62.9 ms · 2,394 req/s | p50 52.8 ms, p99 64.2 ms · 2,385 req/s | p50 53.2 ms, p99 70.3 ms · 2,336 req/s |

The gateway adds 0 to 2.1 ms at p50 with in-memory state and 0.4 to 4.1 ms with shared state,
and at 128 concurrent requests it keeps 99.6% of the upstream's throughput (97.6% with shared
state). Zero errors in every
run. Source: [`overhead.json`](../bench/results/overhead.json).

**Streaming:** the first piece arrives 1.7 ms later than without the gateway (median of 200 rounds, one
request at a time, 2026-12-27). If the first model refuses the connection, the backup's first piece
arrives another 0.5 ms later. A model that hangs costs the whole timeout instead. Source:
[`streaming.json`](../bench/results/streaming.json), `make bench-streaming`.

**The bug this benchmark found.** At 128 concurrent requests the first version did **284 req/s
with a 2.8 s p99** because of httpx's connection pool. With aiohttp: **2,430 req/s with a 63 ms
p99**, against 2,424 req/s for the upstream alone. These are separate 25-second runs with another
load tool, so they differ slightly from the table above
([ADR 0003](adr/0003-aiohttp-for-upstream-calls.md), raw runs in
[`bench/results/adr-0003`](../bench/results/adr-0003/)).

## Cache

5,000 requests at temperature 0, prompts drawn Zipf(s=1) from 2,000 templates:

| Hit rate | Upstream spend saved | Hit latency p50 / p99 | Miss latency p50 / p99 |
|---|---|---|---|
| 77.1% | 77.1% | 0.51 ms / 2.30 ms | 51.6 ms / 63.0 ms |

Known gap: 1,144 upstream calls for 1,082 distinct prompts, because concurrent identical misses
both go upstream; there is no request coalescing yet. Source:
[`cache.json`](../bench/results/cache.json).

## Chaos: the primary fails under load

100 requests/s for 40 s; the primary fails at t = 10 s and recovers at t = 25 s. Upstream timeout
1 s, 2 attempts per model, breaker opens after 5 failures for 5 s.

| Outage | Breaker | Client errors | p50 during outage | p95 during outage | p99 during outage |
|---|---|---|---|---|---|
| Primary hangs (accepts, never answers) | on | 0 of 1,500 | 54.5 ms | 1,055 ms | 1,058 ms |
| Primary hangs | off | 0 of 1,500 | **1,055 ms** | 1,061 ms | 1,080 ms |
| Primary process killed | on | 0 of 1,500 | 54.3 ms | 56.8 ms | 61.5 ms |

A hung upstream is the worst case: without the breaker, every request waits out a timeout before
failing over (a timeout is never retried on the same model). With it, only the requests that trip the breaker, and one probe every 5 s,
pay that. Source: [`chaos.json`](../bench/results/chaos.json).

CI runs a shorter version of all three on every push and fails on regressions
([`bench/check.py`](../bench/check.py)).

## Can a rule pick the model?

**Can a simple rule pick the cheap or the expensive model for you? We tested it, and no.** The labels
come from outcomes: 60 prompts, each answered by Claude Haiku 5.5 and Claude Sonnet 5.5 through the
gateway and compared blind by GPT-4.1. A prompt "needs smart" only if the judge prefers Sonnet's
answer. That was true for 3 of the 58 prompts that could be scored.

| Policy, 58 prompts | As good as Sonnet | Cost |
|---|---|---|
| **Always Haiku** | 55 | $0.011 |
| `auto`, our rule from v1 | 56 | $0.034 |
| Kind of task, learned and held back | 55 | $0.080 |
| Always Sonnet | 58 | $0.242 |

`auto` found 1 of the 3 hard prompts by paying for 4. Random picks do that in 1 of 5 tries. Four other
simple rules did no better on prompts they had not seen, although two of them found all 3 on the prompts
they were made from. So `auto` is off in the shipped configs, and the app names its route. 58 short
questions are too few to prove that no rule can work
([ADR 0013](adr/0013-no-auto-router.md)). Sources:
[`router.json`](../evals/results/router.json) (`make eval-router`, about $0.40) and
[`router-options.json`](../evals/results/router-options.json) (`python -m evals.router_options`, free).

The eval also caught a deployment hazard: Claude 5.5 models spend `max_tokens` on reasoning
first, and at 600 tokens 25 of 60 answers came back truncated or empty.
