# Changelog

Generated from the commit history by [git-cliff](https://git-cliff.org). Do not edit by hand.

## Unreleased

### Features

- **config:** Typed YAML config validated at startup
- **providers:** Provider contract, OpenAI-compatible and mock providers
- **resilience:** Circuit breaker over a pluggable store, full-jitter backoff
- **cache:** Exact-match cache for deterministic requests
- **router:** Rule-based auto routing with an explainable score
- **accounting:** Per-request cost and a client/feature ledger
- **engine:** Request path with retry, failover, breakers and a deadline
- **api:** OpenAI-compatible HTTP API with client keys and a CLI
- **state:** Redis cache and breakers, Postgres ledger for serverless
- **bench:** Mock upstream, load generator and benchmark runner
- **telemetry:** OpenTelemetry spans per request and per upstream attempt
- **demo:** Rate-limited public demo endpoint with fault injection
- **telemetry:** Carry x-request-id into access logs and spans
- **bench:** Keep raw samples, access logs and traces for every run
- **evals:** Outcome-labeled router eval with a cross-vendor judge
- **demo:** Merge configured extra params into demo requests
- **bench:** Quick mode and regression gates for CI

### Fixes

- **bench:** Use aiohttp in the load generator and a Zipf cache workload
- **config:** Only validate demo routes when the demo is enabled

### Performance

- **providers:** Call upstreams with aiohttp instead of httpx

### Documentation

- Design doc covering failure classes and serverless state
- Architecture decision records 0001-0006
- Contributing guide
- README with measured results, evals and quickstart

### Tests

- Config, auth, cache, breaker and provider unit tests
- End-to-end tests against real gateway and upstream processes

### Maintenance

- Scaffold the llm-switchyard package
- **bench:** Record overhead, cache and chaos results
- **deploy:** Vercel gateway config with shared state and the demo on
- **deploy:** Vercel Python function entry point with pinned requirements
- One-command setup with make, docker compose and pre-commit
- Lint, types, tests with Redis and Postgres, and benchmark gates
- Use the ruff-check pre-commit hook id
- Leave the generated changelog to git-cliff in pre-commit

