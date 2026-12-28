# How Switchyard works

The short version is in the [README](../README.md#how-it-works). The reasons are in [DESIGN.md](../DESIGN.md).

Switchyard is an LLM gateway: it speaks the same format as OpenAI's API, so an app that already uses
an OpenAI library switches over by changing its address (`base_url`), key and model name.

## The parts

| | |
|---|---|
| **Routes** | `fast`, `smart` and `best` are ordered lists of models across vendors. Your app picks one by name. A rule that picks for you [did not work](benchmarks.md#can-a-rule-pick-the-model). |
| **Exact cache** | Requests with temperature 0 are answered from cache for $0 in under a millisecond. |
| **Prompt cache** | Providers charge less for the start of a prompt that they still know. Switchyard turns this on for Claude, keeps the start of a conversation unchanged and shows what was reused ([why and when](adr/0012-prompt-caching.md), [how to spend less](spend-less.md)). The saving is not measured yet. |
| **Retry and failover** | Errors are classified: transient ones retry with full-jitter backoff, then move to the next model, all under a deadline. |
| **Streaming** | Answers can arrive piece by piece. A backup model can take over until the first piece has been sent, never after it ([ADR 0009](adr/0009-streaming.md)). |
| **Circuit breakers** | Per model and shared across instances, so a dead model is skipped instead of costing a timeout per request. |
| **Cost ledger** | Every request is charged at the provider-billed price to a client key and a feature. |
| **Spending cap** | `switchyard start` sets the highest possible cost aside before each call to a model, and stops at $1.00 a day by default ([ADR 0010](adr/0010-local-start.md)). |
| **Client keys and limits** | Apps hold gateway keys; only the gateway holds provider keys. Each key sees only its own usage and can have a rate limit and a daily budget. |
| **Tracing** | OpenTelemetry spans per request and per upstream attempt, and a JSON access log. |

## The way of a request

```mermaid
flowchart LR
    C[Client<br/>any OpenAI SDK] -->|Bearer key| A[Auth]
    A --> R[Router<br/>by name]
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

## When a model fails

Upstream failures are classified before anything is retried
([ADR 0001](adr/0001-classify-upstream-failures.md)):

| Upstream result | Action | Counts against the breaker |
|---|---|---|
| Connection error, 408, 409, 429, 5xx | retry with backoff, then the next model | yes |
| Timeout, 401, 402, 403 | next model immediately | yes |
| Other 4xx (OpenRouter sends 400 for an unknown model) | next model once, no retry | no |
