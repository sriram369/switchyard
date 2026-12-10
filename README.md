# Switchyard

[![CI](https://github.com/sriram369/switchyard/actions/workflows/ci.yml/badge.svg)](https://github.com/sriram369/switchyard/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/sriram369/switchyard/python-coverage-comment-action-data/endpoint.json)](https://github.com/sriram369/switchyard/tree/python-coverage-comment-action-data)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab)](pyproject.toml)
[![mypy strict](https://img.shields.io/badge/mypy-strict-2a6db2)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**An LLM gateway that keeps your app answering when providers fail, and tells you what every
feature costs.** It speaks the OpenAI API, so adopting it is a `base_url` change.

[Live demo](SITE_URL) · [Design doc](DESIGN.md) · [Decisions](docs/adr/) · [Benchmarks](#results)

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8080/v1", api_key="<your switchyard key>")
client.chat.completions.create(model="auto", messages=[{"role": "user", "content": "hi"}])
```

## Why

Teams shipping LLM features hit the same problems, usually in production:

1. **Providers fail.** 429s, overloaded 503s and slow tails are normal. Calling one model directly
   shows those failures to users.
2. **Spend is invisible.** The invoice says what the company spent, not which feature did.
3. **Every request pays the top price,** whether it is a yes/no classification or a debugging
   session.
4. **Identical requests are billed again and again.**
5. **Provider keys spread** into every service.

## What it does

| | |
|---|---|
| **Routing** | Named routes (`fast`, `smart`) are ordered fallback chains across vendors. `auto` scores each request and picks one, and says why in a header. |
| **Retry and failover** | Upstream errors are classified ([ADR 0001](docs/adr/0001-classify-upstream-failures.md)): transient ones retry with full-jitter backoff, then fail over; 4xx rejections try the next model once. Every request has a deadline. |
| **Circuit breakers** | Per model, shared across instances through Redis. A dead model is skipped instead of costing a timeout per request. |
| **Exact cache** | Deterministic requests (temperature 0) are answered from cache for $0. |
| **Cost ledger** | Every request is charged, at the provider-billed price, to the client key and the `x-switchyard-feature` header. `GET /v1/usage?group_by=feature`. |
| **Client keys** | Apps get gateway keys; only the gateway holds provider keys. It refuses to start open. |
| **Observability** | OpenTelemetry spans per request and per upstream attempt; a JSON access log; and every response explains itself. |

Real headers from a `model: "auto"` request asking to debug a Python snippet:

```http
x-switchyard-route: smart
x-switchyard-route-reason: auto score=0.60 (code+reasoning)
x-switchyard-target: openrouter/anthropic/claude-sonnet-5.5
x-switchyard-cache: skip
x-switchyard-cost-usd: 0.00065934
x-switchyard-cost-source: provider
x-switchyard-attempts: openrouter/anthropic/claude-sonnet-5.5=ok
```

And from a route whose first model ID was wrong, where OpenRouter answered 400 and the gateway
moved on:

```http
x-switchyard-attempts: openrouter/nonexistent/model-xyz=error:400, openrouter/google/gemini-3.1-flash-lite=ok
```

## How it works

```mermaid
flowchart LR
    C[Client<br/>any OpenAI SDK] -->|Bearer key| A[Auth]
    A --> R[Router<br/>named or auto]
    R --> K{Exact cache}
    K -->|hit, $0| C
    K -->|miss| E[Executor<br/>retry, backoff, deadline]
    E -->|breaker closed| T1[Target 1]
    E -->|fail over| T2[Target 2]
    E --> T3[Target 3]
    E --> L[(Ledger)]
    K -.-> RS[(Redis)]
    E -.breakers.-> RS
    L -.-> PG[(Postgres)]
```

On serverless, memory doesn't survive between requests, so the cache and breakers live in Redis
and the ledger in Postgres ([ADR 0002](docs/adr/0002-shared-state-redis-and-postgres.md)). The
full reasoning is in [DESIGN.md](DESIGN.md).

## Results

All numbers are produced by commands in this repo, against the real gateway process. Raw
requests, access logs and traces for every run are in [`bench/results/raw/`](bench/results/raw/).

Measured 2026-12-10 on an Apple M4 (10 cores, 16 GB) at commit `d763529`, with the gateway, a mock
upstream (fixed 50 ms latency) and the load generator on the same machine. Reproduce with
`make bench`.

### Overhead: how much the gateway adds

| Concurrency | Direct to upstream | Gateway, memory state | Gateway, Redis + Postgres state |
|---|---|---|---|
| 1 | p50 52.4 ms · 19 req/s | p50 54.7 ms · 18 req/s | p50 57.2 ms · 18 req/s |
| 32 | p50 52.4 ms, p99 61.7 ms · 604 req/s | p50 53.0 ms, p99 66.3 ms · 594 req/s | p50 54.1 ms, p99 79.3 ms · 579 req/s |
| 128 | p50 51.4 ms, p99 89.7 ms · 2,412 req/s | p50 52.1 ms, p99 75.5 ms · 2,380 req/s | p50 53.7 ms, p99 108.4 ms · 2,243 req/s |

The gateway adds 0.6 to 2.3 ms at p50 with in-memory state and 1.7 to 4.8 ms with shared state.
At 128 concurrent requests the direct run's p99 came out higher than the gateway's; at that
concurrency p99 on one shared machine is noisy, so read the p99 column as a range, not a ranking.
Errors: zero in every run. Source: [`bench/results/overhead.json`](bench/results/overhead.json).

**The bug this benchmark found.** The first measurement at 128 concurrent requests was **284
req/s with a 2.8 s p99**. The cause was httpx's connection pool; switching upstream calls to
aiohttp gave **2,406 req/s with an 80 ms p99**
([ADR 0003](docs/adr/0003-aiohttp-for-upstream-calls.md)).

### Cache

5,000 requests at temperature 0, prompts drawn Zipf(s=1) from 2,000 templates:

| Hit rate | Upstream spend saved | Hit latency p50 / p99 | Miss latency p50 / p99 |
|---|---|---|---|
| 77.1% | 77.1% | 0.46 ms / 2.15 ms | 51.3 ms / 73.3 ms |

Known gap: 1,144 upstream calls for 1,082 distinct prompts, because concurrent identical misses
both go upstream (no request coalescing yet). Source: [`bench/results/cache.json`](bench/results/cache.json).

### Chaos: the primary upstream fails under load

100 requests/s for 40 s; the primary fails at t = 10 s and recovers at t = 25 s. Upstream timeout
1 s, 2 attempts per target, breaker opens after 5 failures for 5 s.

| Outage | Breaker | Client errors | p50 during outage | p99 during outage |
|---|---|---|---|---|
| Primary hangs (accepts, never answers) | on | 0 of 1,500 | 54.1 ms | 1,100.7 ms |
| Primary hangs | off | 0 of 1,500 | **2,083.3 ms** | 2,135.7 ms |
| Primary process killed | on | 0 of 1,500 | 52.6 ms | 58.3 ms |

A hung upstream is the worst case: without the breaker, every request waits out two timeouts
before failing over. With it, only the requests that trip the breaker, and one probe every 5 s,
pay that. Source: [`bench/results/chaos.json`](bench/results/chaos.json).

## Evals

**Does `auto` route the right requests to the expensive model?** Labels come from outcomes, not
opinions: 60 prompts answered by both Claude Haiku 5.5 and Claude Sonnet 5.5 through the gateway,
compared blind by GPT-4.1. A prompt "needs smart" only if the judge prefers Sonnet's answer.

| Policy (58 scored prompts) | Quality: as good as Sonnet | Cost vs always Sonnet |
|---|---|---|
| Always Haiku | 93.1% | 4.5% |
| `auto` | 94.8% | 13.7% |
| Always Sonnet | 100% | 100% |

The honest reading: Haiku 5.5 matched Sonnet 5.5 on 54 of 58 prompts, and in the 4 it lost, the
judge called both answers correct. So most of the saving comes from defaulting to the cheap model,
and the rule-based router does not yet predict which prompts need Sonnet (precision and recall
25%). A learned router trained on these outcome labels is the next step
([ADR 0004](docs/adr/0004-rule-based-auto-router.md)). Two prompts were excluded because an answer
was truncated. Source: [`evals/results/router.json`](evals/results/router.json), reproduce with
`make eval-router` (about $0.40).

The eval also caught a deployment hazard: Claude 5.5 models spend `max_tokens` on reasoning before
answering, and at 600 tokens 25 of 60 answers came back truncated or empty.

Switchyard's sibling project, [ClaimBench](https://github.com/sriram369/claimbench), benchmarks
whether agents falsely claim they finished a task, and can run its models through this gateway by
setting its base URL.

## Quickstart

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), and Docker for Redis and Postgres.

```shell
git clone https://github.com/sriram369/switchyard && cd switchyard
make setup      # venv, dependencies, pre-commit, .env
make demo       # gateway on :8080 against mock upstreams: no keys, no spend
```

In another terminal:

```shell
curl -s localhost:8080/v1/chat/completions -H 'content-type: application/json' \
  -d '{"model": "fast", "messages": [{"role": "user", "content": "hello"}]}' -D - -o /dev/null
```

The mock config's primary upstream fails half its calls, so you will see failover in the
`x-switchyard-attempts` header. For real models, put an [OpenRouter](https://openrouter.ai/keys)
key and a client key in `.env`, then `make serve`. For shared state, `make up` and set
`REDIS_URL` and `DATABASE_URL`.

### Configuration

[`switchyard.yaml`](switchyard.yaml) defines providers, routes with prices, auto routing, cache
and resilience; [`deploy/vercel.yaml`](deploy/vercel.yaml) is the serverless deployment with the
demo enabled. Configs are validated at startup and unknown keys are errors.

### Deploying

- **Vercel**: `api/index.py` and `vercel.json`. Set `SWITCHYARD_CONFIG=deploy/vercel.yaml`,
  `OPENROUTER_API_KEY`, `SWITCHYARD_API_KEYS`, `REDIS_URL` and `DATABASE_URL`.
- **Containers**: `docker build .` or `docker compose --profile gateway up`.

## Engineering

- **Tests**: unit tests with a scripted provider and fake clock, integration tests against real
  Redis, Postgres and HTTP upstreams, and end-to-end tests that start the real gateway and kill an
  upstream process. `make check`.
- **CI**: ruff, mypy `--strict`, all tests with Redis and Postgres services, coverage, and
  benchmark regression gates on every push ([`bench/check.py`](bench/check.py)).
- **Decisions**: [DESIGN.md](DESIGN.md) and [ADRs](docs/adr/).
- **Changelog**: generated from conventional commits ([CHANGELOG.md](CHANGELOG.md)).

## Status

v0.1. Working and measured: everything above. Not yet: streaming (rejected with a clear 400),
per-client budgets, request coalescing, a learned router. See
[DESIGN.md section 8](DESIGN.md#8-future-work).

## License

[MIT](LICENSE)
