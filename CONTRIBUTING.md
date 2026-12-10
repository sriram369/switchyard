# Contributing

## Setup

```shell
make setup   # .venv, dev tools, pre-commit hooks, .env from .env.example
make up      # Redis and Postgres in Docker
make check   # ruff, mypy --strict, and every test
```

Without Docker, the Redis and Postgres tests skip themselves and everything else still runs:
`make test-unit`.

## How the code is organized

| Path | What it owns |
|---|---|
| `src/switchyard/engine.py` | The request path: route, cache, retry, failover, breakers, deadline, accounting |
| `src/switchyard/router.py` | Named routes and the `auto` difficulty score |
| `src/switchyard/resilience.py` | Circuit breaker over a pluggable store, backoff |
| `src/switchyard/state.py` | Redis and Postgres backends for serverless |
| `src/switchyard/providers/` | Upstream adapters and the failure classification |
| `src/switchyard/app.py` | HTTP API, auth, demo endpoint, access log |
| `bench/` | Mock upstream, load generator, benchmarks, regression gates |
| `evals/` | Router eval with real models |
| `docs/adr/` | Why things are the way they are |

Start with [DESIGN.md](DESIGN.md), then the ADRs.

## Rules

- **Tests come with the change.** Use the scripted provider and fake clock in `tests/conftest.py`
  so retries, backoff and breaker timing are exact; never `sleep` in a unit test.
- **Numbers come from runs.** If a change affects latency, cache behavior or failover, run the
  relevant `make bench-*` target and commit the new results with the change. Never edit a result
  file by hand.
- **Decisions get an ADR.** A change that a future reader would ask "why?" about gets a record in
  `docs/adr/`.
- **Commits are small and conventional** (`feat:`, `fix:`, `perf:`, `docs:`, `test:`, `build:`,
  `ci:`, `chore:`), because `CHANGELOG.md` is generated from them with `make changelog`.
- **No secrets in the repo.** Keys live in `.env` (gitignored) or your deployment's environment;
  a pre-commit hook rejects OpenRouter keys.

## Releasing

1. `make check` and `make bench-quick` pass.
2. Bump `version` in `pyproject.toml` and `src/switchyard/__init__.py`.
3. `git cliff --tag vX.Y.Z -o CHANGELOG.md`, then commit the version bump and changelog together.
4. `git tag vX.Y.Z && git push --tags`, then
   `gh release create vX.Y.Z --notes "$(git cliff --latest --strip all)"`.
