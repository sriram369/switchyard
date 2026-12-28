# Switchyard design

Status: implemented in release 0.1.0 (v1). This document records what the gateway does, why each decision was
made, and what it deliberately does not do.

## 1. Problem

Teams that ship LLM features hit the same five problems, usually one at a time and usually in
production:

1. **Providers fail.** Rate limits (429), overloaded models (503), regional outages and slow
   tails are normal. An app that calls one model directly shows those failures to its users.
2. **Spend is invisible.** The provider invoice says what the company spent, not which feature
   or which customer spent it.
3. **Every request pays the top price.** A one-line classification and a multi-step debugging
   question go to the same expensive model.
4. **Identical requests are paid for repeatedly.** Deterministic prompts (classification,
   extraction, eval suites) are re-run and re-billed.
5. **Keys spread.** Every service holds a provider key, so rotating or capping one is a project.

Switchyard is one service between apps and models that handles all five, behind the OpenAI chat
completions API, so adopting it is a `base_url` change.

## 2. Goals and non-goals

Goals:

- Drop-in OpenAI compatibility for `POST /v1/chat/completions`, including `tools`,
  `tool_choice`, `response_format` and any other field, passed through untouched.
- No client sees an error that another configured model could have answered.
- Every request is attributed to a client and a feature, with its real cost.
- Behavior is explainable per request, in response headers, without reading logs.
- Runs on a laptop with no dependencies, and on serverless with shared state.

Non-goals for 0.1.0:

- **Streaming.** 0.1.0 rejected it with a clear 400. It was added later: section 4.10.
- **Semantic caching.** Returning an answer for a *similar* prompt is a correctness risk that
  needs an eval of its own. 0.1.0 caches exact matches only.
- **Prompt or response logging.** The gateway records tokens and cost, never content.

## 3. Architecture

```mermaid
flowchart LR
    C[Client<br/>any OpenAI SDK] -->|Bearer key| A[Auth<br/>key to client name]
    A --> R[Router<br/>by name]
    R --> K{Exact cache}
    K -->|hit, $0| C
    K -->|miss| E[Executor]
    E -->|breaker closed| T1[Target 1]
    E -->|retry, then fail over| T2[Target 2]
    E --> T3[Target 3]
    E --> L[(Ledger<br/>cost per client + feature)]
    K -.-> RS[(Redis)]
    E -.breaker state.-> RS
    L -.-> PG[(Postgres)]
```

The request path lives in one function, `Engine.complete` (`src/switchyard/engine.py`):

1. **Authenticate.** The bearer key maps to a client name. That name, not a header, is who the
   spend is charged to, so attribution can't be spoofed.
2. **Route.** A request names a route (`fast`, `smart` or `best`).
3. **Cache.** Deterministic requests are looked up by a hash of the semantic request.
4. **Execute.** Targets are tried in order, each guarded by a circuit breaker, with retries,
   backoff and a deadline.
5. **Account.** The cost is recorded against client, feature, route and target.
6. **Explain.** Response headers say the route, why, the target, every attempt, cache status and
   cost.

## 4. Decisions

### 4.1 Routes are ordered fallback chains

A route is a list of `(provider, model, price)` targets. The first is preferred and the rest are
fallbacks, ideally on different model vendors so one vendor's outage doesn't take out the whole
route. Configuration is YAML, validated at startup with Pydantic, with unknown keys rejected so a
typo fails the deploy instead of silently changing behavior.

### 4.2 Failures are classified, not just counted

Not all failures mean the same thing, and treating them alike is the most common gateway bug.

| Upstream result | Disposition | Gateway action | Counts against health |
|---|---|---|---|
| Connection error, 408, 409, 429, 5xx, 200 with no choices | retry | retry same target with backoff, then next target | yes |
| Client-side timeout, 401, 402, 403 | failover | next target immediately | yes |
| Other 4xx (400, 404, 413, 422) | rejected | next target once, no retry | **no** |

The "rejected" class exists because of a measured behavior: OpenRouter returns **400**, not 404,
for an unknown model ID, and models differ in context window and supported parameters. A 4xx is
specific to one target, so another target may accept the same request. But it is not evidence
the target is unhealthy (the request may be at fault), so it never opens a circuit. If every
target rejects, the client gets the upstream 4xx, because then it really is the request.

### 4.3 Retries: full-jitter exponential backoff under a deadline

Backoff is uniform in `[0, min(max, base * 2^attempt)]` (AWS "full jitter"), which spreads
synchronized retries after an outage. Every request has a total deadline (default 60 s); each
attempt's timeout is the smaller of the provider timeout and the time left, so retries can never
push a request past its deadline.

### 4.4 Circuit breakers per target, not per provider

Through an aggregator, "the provider" is one endpoint serving hundreds of models; one model can
be down while the rest are fine. Breakers are keyed by `provider/model`.

After `threshold` consecutive failures a breaker opens and the target is skipped (no timeout
paid) for `reset_s`. Then it is half-open: exactly one probe request is allowed through. Success
closes it; failure reopens it for a full window.

### 4.5 Exact cache, deterministic requests only

The key is SHA-256 over the canonical JSON of the route name plus every request field except
`user`, `stream`, `stream_options`, `metadata` and `model` (the route stands in for the model).
By default only `temperature: 0, n: 1` requests are cached, because returning a stored answer to
a sampled request silently changes what the caller asked for. Callers can override per request
with `x-switchyard-cache: force | bypass`.

A cache hit costs $0 and is recorded in the ledger with the cost it *would* have had, so the
savings are measurable rather than claimed.

### 4.6 Cost: provider-billed first, price table second

OpenRouter reports the billed cost of each request (`usage.cost`), which includes discounts and
prompt-caching credits that a price table can't know. The gateway uses it when present and
falls back to `tokens * price` from config. The `x-switchyard-cost-source` header says which.

### 4.7 The app names its route

v1 had a rule that guessed how hard a request is, `auto`. We compared it with four other simple rules
on 58 saved outcomes. On prompts they had not seen, none clearly beat always using the cheap model. So
`auto` is off in the shipped configs. The code stays, and an owner can turn it on
([ADR 0013](docs/adr/0013-no-auto-router.md)).

### 4.8 The gateway never runs open

The gateway spends real money, so client auth is on by default and the process refuses to start
if auth is required and no keys are configured. Keys are compared in constant time.

### 4.9 The claim check compares words with the tool record

With `x-switchyard-verify: observe | enforce`, the gateway compares "I've sent the email" with the tool
calls and results in the same request ([ADR 0008](docs/adr/0008-claim-check.md)). It lives in
`src/switchyard/claims/`:

| Module | Job |
|---|---|
| `record.py` | Joins tool calls to their results |
| `results.py` | Reads whether a tool result reports success, failure or neither |
| `extract.py`, `model_extractor.py` | List the claims in an answer, by word rules or with a small model. They never see tool results |
| `decide.py` | Compares claims with the record. Plain code, no model |
| `readback.py` | Finds writes that were not read back, or that read back differently |
| `guard.py` | `observe` and `enforce`: labels, one retry, notice. Stops a retry that would repeat an action |
| `offline.py` | The same check over saved conversations, for `switchyard check-claims` |
| `words.py` | Small text and JSON helpers |

With the header off, none of this runs. A test compares requests, responses and logs with a recording
of the v0.1.0 release, byte for byte. An error inside the check is logged and the answer goes out
marked `unverifiable`.

### 4.10 Streaming: failover until the first piece

With `stream: true` the executor waits for the first chunk with real content. Until then, retry,
failover and breakers work as above, and a total failure is an ordinary HTTP error. After it, the
model is never switched: if the stream breaks, the client gets a chunk with an `error` and no
`[DONE]` ([ADR 0009](docs/adr/0009-streaming.md)).

| Module | Job |
|---|---|
| `providers/sse.py` | Reads a provider's event stream and turns every kind of broken stream into a `ProviderError` |
| `chunks.py` | Decides what counts as a first piece, puts chunks together into an answer, and the reverse |
| `answer_stream.py` | One running answer: time limits, the error chunk, the claim check at the end |
| `engine.py` | Opens the stream, then charges and saves the answer when it ends, also if the client hung up |

### 4.11 `switchyard start`: one person, one computer

`start` finds or asks for the provider key, writes the config and runs the same engine as `serve`
([ADR 0010](docs/adr/0010-local-start.md)). It adds three things that `serve` doesn't have:

| Module | Job |
|---|---|
| `start.py`, `keychain.py` | Setup, and the key in the system keychain or nowhere |
| `spending.py` | The daily cap. The engine holds the highest cost of each upstream call before it, and settles after it |
| `local.py`, `page/` | Refuses other `Host`, `Origin` and `Sec-Fetch-Site` values, serves the status page, and explains errors |

`serve` runs without them: its purse has no limit and requests are not changed.

## 5. The serverless problem: state

The first version kept the cache, breakers and ledger in process memory. That is correct for a
single long-running server and **wrong on serverless**. On Vercel each request may land on a
different, short-lived function instance:

| State | In-memory on serverless | Consequence |
|---|---|---|
| Cache | each instance has its own, lost on cold start | hit rate collapses to near zero |
| Circuit breakers | each instance learns about an outage separately | every cold instance pays timeouts against a dead target |
| Ledger | lost when the instance is recycled | spend numbers are silently wrong |

So state is behind three small interfaces with two backends each:

| State | Interface | Local / tests | Shared (serverless, multi-replica) | Why that store |
|---|---|---|---|---|
| Cache | `Cache` | `MemoryCache` (LRU + TTL) | `RedisCache` (`SET EX`) | TTL is native, reads are sub-millisecond, losing it is harmless |
| Breakers | `BreakerStore` | `MemoryBreakerStore` | `RedisBreakerStore` | needs atomic counters and expiring keys shared by every instance |
| Ledger | `Ledger` | `MemoryLedger` | `PostgresLedger` | money needs durability and `GROUP BY`, not a cache |

The breaker algorithm is written once against `BreakerStore`, three keys per target:

- `fails`: consecutive failure counter (`INCR`, expires after inactivity)
- `open`: present while the circuit is open (`SET PX reset_ms`): its expiry *is* the reset timer
- `probe`: the half-open probe slot (`SET NX PX`), so across every instance exactly one probe
  runs

State is derived, not stored: `open` exists means OPEN; otherwise `fails >= threshold` means
HALF_OPEN; otherwise CLOSED. Using key expiry as the timer means no instance has to be awake to
close a circuit.

Selection is by environment: `REDIS_URL` and `DATABASE_URL` switch the backends on. A config
flag `state.require_shared: true` makes the process refuse to start without them, so a
production deploy can't quietly fall back to per-instance memory.

Failure of the state stores is handled by severity: a Redis error on cache read or write is a
miss (logged), because the cache is an optimization; a breaker-store error fails open (the call
is allowed), because a broken breaker must not block traffic; a ledger write error is logged and
the response is still returned, because the client already received the model's work.

### 5.1 Access to usage and per-client limits

`GET /v1/usage` returns only the caller's own rows; clients listed in `auth.admin_clients` see
everyone's. `auth.client_limits` gives a client a per-minute rate and a daily spend cap, counted in
Redis when state is shared, so a key handed to another app has a hard ceiling.

### 5.2 There is no hosted gateway

Switchyard is something you run, with your own provider key. The website calls no model: it replays
requests recorded in this repository and labels each with its date, commit and whether the models
were real or simulated ([ADR 0007](docs/adr/0007-no-hosted-demo.md)).

## 6. Observability

Every response carries:

| Header | Example |
|---|---|
| `x-switchyard-route` | `smart` |
| `x-switchyard-route-reason` | `requested` |
| `x-switchyard-target` | `openrouter/anthropic/claude-sonnet-5.5` |
| `x-switchyard-attempts` | `openrouter/nonexistent/model=error:400, openrouter/google/gemini-3.1-flash-lite=ok` |
| `x-switchyard-cache` | `hit`, `miss` or `skip` |
| `x-switchyard-cost-usd`, `x-switchyard-cost-source` | `0.00065934`, `provider` |
| `x-switchyard-claim`, `-claim-reason`, `-claim-detail`, `-claim-extractor` | `conflict_found`, `tool_failed`, ..., `rules`, only with `x-switchyard-verify` |
| `x-request-id` | echoed from the client or generated |

`GET /v1/usage?group_by=user|feature|route|target` returns requests, cache hits, tokens, cost and
savings per group. For the providers' own prompt cache it adds `cached_tokens`, `cache_write_tokens` and
`prompt_cache_saved_usd`, which are `null` if no provider reported them, and
`prompt_tokens_with_cache_report`, the input that they are about
([ADR 0012](docs/adr/0012-prompt-caching.md)).

## 7. Testing and measurement

- **Unit and API tests** use a scripted fake provider and an injected clock, so every retry,
  backoff, breaker transition and deadline is asserted exactly, with no sleeps.
- **Backend tests** run the Redis and Postgres implementations against real servers (services in
  CI).
- **Benchmarks** (`bench/`) run the real gateway process against a mock OpenAI-compatible
  upstream: gateway overhead and p50/p99 latency under load, cache savings, and a chaos run that
  kills the primary upstream mid-load. Every number in the README comes from these commands.

## 8. Future work

- OpenTelemetry spans per attempt.
- Semantic cache behind an eval gate.
- Cheap model first, and the expensive one only if a check fails
  ([ADR 0013](docs/adr/0013-no-auto-router.md)). That needs a check that finds wrong work. Ours found 14 of 65
  false claims ([ADR 0008](docs/adr/0008-claim-check.md#the-held-out-run)), so not now.
