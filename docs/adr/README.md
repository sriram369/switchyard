# Architecture decision records

Each record states one decision, the context that forced it, and its consequences, including the
ones we don't like. Format: [Michael Nygard's ADRs](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions).

| # | Decision | Date |
|---|---|---|
| [0001](0001-classify-upstream-failures.md) | Classify upstream failures into retry, failover and rejected | 2026-12-09 |
| [0002](0002-shared-state-redis-and-postgres.md) | Redis for cache and breakers, Postgres for the ledger | 2026-12-09 |
| [0003](0003-aiohttp-for-upstream-calls.md) | aiohttp, not httpx, for upstream calls | 2026-12-09 |
| [0004](0004-rule-based-auto-router.md) | A rule-based auto router, measured against outcomes (no longer recommended, see 0013) | 2026-12-09 |
| [0005](0005-exact-cache-deterministic-only.md) | Exact-match cache for deterministic requests only | 2026-12-09 |
| [0006](0006-public-demo-protection.md) | Protecting a public demo that spends real money (superseded by 0007) | 2026-12-09 |
| [0007](0007-no-hosted-demo.md) | No hosted demo: replay recordings, and users bring their own key | 2026-12-27 |
| [0008](0008-claim-check.md) | Claim check: compare "it's done" with the tool record and read results back on request | 2026-12-27 |
| [0009](0009-streaming.md) | Streaming: another model can take over only before the first piece | 2026-12-27 |
| [0010](0010-local-start.md) | `switchyard start`: keychain, local-only page, and a spending cap that holds the highest cost first | 2026-12-27 |
| [0011](0011-starter-models.md) | The models in the starter config: three makers per route, and a third route for the strongest | 2026-12-27 |
| [0012](0012-prompt-caching.md) | Prompt caching: turn it on for Claude, with prices for each model | 2026-12-27 |
| [0013](0013-no-auto-router.md) | Don't recommend the `auto` route: held back, no simple rule beat the cheap model | 2026-12-27 |
| [0014](0014-reviewer.md) | Proposed, waiting for ClaimBench's held-out run: an opt-in reviewer that looks for mismatches, with code that checks what it says | 2026-12-27 |
