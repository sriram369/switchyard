# 0001. Classify upstream failures into retry, failover and rejected

Date: 2026-12-09. Status: accepted.

## Context

A gateway that treats every upstream error the same either retries requests that can never
succeed, or gives up on requests another model would have answered. The first design had three
classes: retry (timeouts, 429, 5xx), failover (401/403/404) and fatal (other 4xx, returned to the
client immediately).

Testing against OpenRouter showed the fatal class was wrong: an unknown model ID comes back as
**400**, not 404, and models differ in context window and supported parameters. A 4xx from one
target says nothing about the next target.

## Decision

| Result | Class | Action | Counts against breaker |
|---|---|---|---|
| Timeout, connection error, 408, 409, 429, 5xx, 200 without choices | retry | retry same target with backoff, then next | yes |
| 401, 402, 403 | failover | next target immediately | yes |
| Other 4xx | rejected | next target once, no retry | no |

If every target rejects, the client gets the last 4xx, because then the request really is at
fault.

## Consequences

- A misconfigured model ID costs one fast 400 per request instead of an outage, and the
  `x-switchyard-attempts` header shows it.
- A genuinely bad request is tried once per target (at most three fast 4xx calls) before the
  client sees the error. Rejected calls are not billed by providers.
- Rejections never open a circuit, so one client's oversized prompts can't take a model away from
  everyone else.
