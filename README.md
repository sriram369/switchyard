<p align="center">
  <picture>
    <source srcset="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/logo-dark.svg" media="(prefers-color-scheme: dark)">
    <source srcset="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/logo-light.svg" media="(prefers-color-scheme: light)">
    <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/logo-light.svg" alt="Switchyard" width="360" />
  </picture>
</p>

<p align="center">
  <strong>Keep answering when a model doesn't.</strong><br/>
  An OpenAI-compatible LLM gateway with routing, caching, failover and cost per feature.
</p>

<p align="center">
  <a href="https://switchyard-llm.vercel.app">Site</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#give-it-to-your-coding-agent">For your agent</a> ·
  <a href="https://github.com/sriram369/claimbench">ClaimBench</a>
</p>

<p align="center">
  <a href="https://github.com/sriram369/switchyard/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/sriram369/switchyard/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
  <a href="https://github.com/sriram369/switchyard/tree/python-coverage-comment-action-data"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/sriram369/switchyard/python-coverage-comment-action-data/endpoint.json&style=flat-square" alt="coverage" /></a>
  <a href="https://github.com/sriram369/switchyard/releases"><img src="https://img.shields.io/github/v/release/sriram369/switchyard?style=flat-square&color=e8541c" alt="release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT license" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=flat-square" alt="Python 3.12+" /></a>
</p>

<p align="center">
  <strong>0 client errors while the primary model hung for 15 s under load, at 54 ms p50 (1,055 ms without the breaker).</strong><br/>
  <strong>0 to 2.1 ms p50 overhead · 77% of upstream spend saved by the cache on a Zipf workload.</strong><br/>
  <a href="#benchmarks">Every number, with its raw data and the command that reproduces it →</a>
</p>

---

Apps that call one model directly show that model's 429s, 503s and slow tails to their users, and
the invoice says what the company spent, not which feature spent it. Switchyard sits between your
apps and the models they call. Change one `base_url` and every request gets:

| | |
|---|---|
| 🔀 **Routing** | Named routes (`fast`, `smart`) are fallback chains across vendors; `auto` scores each request and picks one. |
| ♻️ **Exact cache** | Deterministic requests (temperature 0) are answered from cache for $0 in under a millisecond. |
| 🔁 **Retry and failover** | Errors are classified: transient ones retry with full-jitter backoff, then move to the next model, all under a deadline. |
| 🧯 **Circuit breakers** | Per model and shared across instances, so a dead model is skipped instead of costing a timeout per request. |
| 💸 **Cost ledger** | Every request is charged at the provider-billed price to a client key and a feature. |
| 🔑 **Client keys and limits** | Apps hold gateway keys; only the gateway holds provider keys. Each key sees only its own usage and can have a rate limit and a daily budget. |
| 🔭 **Tracing** | OpenTelemetry spans per request and per upstream attempt, a JSON access log, and headers that explain every response. |

<p align="center">
  <a href="https://switchyard-llm.vercel.app"><img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/site-hero.jpg" alt="The Switchyard site: headline, install command and the request-path diagram" width="760" /></a>
</p>

---

## Use Switchyard

<table>
<tr>
<td width="33%" valign="top">

<h3>🔌 Point my app at it</h3>

Keep your OpenAI SDK. Change `base_url` and the model name; tools, JSON mode and every other
field pass through.

**[→ Point an app at it](#point-your-app-at-it)**

</td>
<td width="33%" valign="top">

<h3>🛠️ Run it myself</h3>

One `uvx` command runs it from GitHub with mock upstreams: no install, no keys. `switchyard init` writes a config you own;
Docker Compose adds Redis and Postgres.

**[→ Quickstart](#quickstart)**

</td>
<td width="33%" valign="top">

<h3>🤖 Give it to my coding agent</h3>

One line for Claude Code, Cursor or Codex. The agent installs it, writes the config, points your
client at it and verifies with a real request.

**[→ For your agent](#give-it-to-your-coding-agent)**

</td>
</tr>
</table>

---

## Quickstart

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Try it without installing anything
or holding any key:

```shell
uvx --from git+https://github.com/sriram369/switchyard switchyard serve --mock    # mock upstreams: no keys, no spend
```

Or install the `switchyard` command and write a config you can edit:

```shell
uv tool install git+https://github.com/sriram369/switchyard      # or: pip install "git+https://github.com/sriram369/switchyard"
switchyard init --mock          # writes switchyard.yaml
switchyard serve --port 8080
```

In another terminal:

```shell
curl -s -D - -o /dev/null localhost:8080/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model": "fast", "temperature": 0, "messages": [{"role": "user", "content": "hello"}]}'
```

The mock config's first upstream fails half its calls on purpose, so the `x-switchyard-attempts`
header shows retries and failover. Send the same request again and `x-switchyard-cache` says
`hit`.

**Real models.** `switchyard init --force` writes a config with Claude, Gemini, GPT and DeepSeek
through [OpenRouter](https://openrouter.ai/keys). Then:

```shell
export OPENROUTER_API_KEY=...                              # your provider key
export SWITCHYARD_API_KEYS="app:$(openssl rand -hex 16)"   # keys your apps use; "app" is who pays
switchyard serve --port 8080
```

### Point your app at it

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8080/v1", api_key="<a key from SWITCHYARD_API_KEYS>")
client.chat.completions.create(
    model="auto",  # or "fast" / "smart"
    messages=[{"role": "user", "content": "hi"}],
    extra_headers={"x-switchyard-feature": "search"},  # spend is grouped by feature
)
```

Every response explains itself. Real headers from an `auto` request asking to debug a Python
snippet:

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

Spend so far: `GET /v1/usage?group_by=feature` (or `user`, `route`, `target`).

### Give it to your coding agent

Paste this into Claude Code, Cursor or Codex inside your project:

```text
Set up Switchyard in this project: read https://switchyard-llm.vercel.app/agents.md and follow it step by step.
```

[`agents.md`](docs/agents.md) walks the agent through install, config, keys from the environment
(never hardcoded), pointing your client at the gateway, verifying with a real request, and
troubleshooting. A fresh Claude Code session with nothing but that prompt set the gateway up end to
end in under 3 minutes ([transcript](docs/evidence/fresh-agent-2026-12-10/)). [`llms.txt`](docs/llms.txt) indexes the docs for LLMs.

### Run it with shared state

On serverless, memory doesn't survive between requests, so the cache and breakers live in Redis
and the ledger in Postgres ([ADR 0002](docs/adr/0002-shared-state-redis-and-postgres.md)):

```shell
git clone https://github.com/sriram369/switchyard && cd switchyard
make setup && make up            # venv + hooks, then Redis and Postgres in Docker
REDIS_URL=redis://localhost:6379/0 \
DATABASE_URL=postgresql://switchyard:switchyard@localhost:5432/switchyard \
  .venv/bin/switchyard serve --config switchyard.yaml
```

Deploy targets: Vercel (`api/index.py`, `vercel.json`, `deploy/deploy.sh`) with shared state
([`deploy/vercel-shared.yaml`](deploy/vercel-shared.yaml)), or any container platform
(`Dockerfile`, `docker compose --profile gateway up`).

The [hosted demo](https://switchyard-llm.vercel.app/#demo) runs on serverless instances with
in-memory state ([`deploy/vercel.yaml`](deploy/vercel.yaml)), so its cache, breakers and spend
caps are per warm instance; [DESIGN.md section 5.2](DESIGN.md#52-the-hosted-demo-runs-without-shared-state)
lists exactly what that changes. Routing, retries, failover and per-request cost behave the same.

## How a request flows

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

Upstream failures are classified before anything is retried
([ADR 0001](docs/adr/0001-classify-upstream-failures.md)):

| Upstream result | Action | Counts against the breaker |
|---|---|---|
| Connection error, 408, 409, 429, 5xx | retry with backoff, then the next model | yes |
| Timeout, 401, 402, 403 | next model immediately | yes |
| Other 4xx (OpenRouter sends 400 for an unknown model) | next model once, no retry | no |

## Benchmarks

Every number below comes from commands in this repo, run against the real gateway process. Raw
requests, access logs and OpenTelemetry traces for each run are in
[`bench/results/raw/`](bench/results/raw/), and the [site](https://switchyard-llm.vercel.app) has
a drill-down page per run. They measure the shared-state setup (Redis and Postgres), not the
in-memory hosted demo.

Measured 2026-12-10 on an Apple M4 (10 cores, 16 GB), all suites at commit
[`a22183e`](https://github.com/sriram369/switchyard/commit/a22183e). The gateway, a mock
upstream with a fixed 50 ms latency, and the load generator share the machine. Reproduce with
`make bench`.

### Overhead

| Concurrency | Direct to upstream | Gateway, memory state | Gateway, Redis + Postgres state |
|---|---|---|---|
| 1 | p50 53.1 ms · 19 req/s | p50 55.2 ms · 18 req/s | p50 57.2 ms · 18 req/s |
| 32 | p50 53.6 ms, p99 56.6 ms · 596 req/s | p50 54.0 ms, p99 63.9 ms · 590 req/s | p50 55.1 ms, p99 66.4 ms · 578 req/s |
| 128 | p50 52.9 ms, p99 62.9 ms · 2,394 req/s | p50 52.8 ms, p99 64.2 ms · 2,385 req/s | p50 53.2 ms, p99 70.3 ms · 2,336 req/s |

The gateway adds 0 to 2.1 ms at p50 with in-memory state and 0.4 to 4.1 ms with shared state,
and at 128 concurrent requests it keeps 99.6% of the upstream's throughput (97.6% with shared
state). Zero errors in every
run. Source: [`overhead.json`](bench/results/overhead.json).

**The bug this benchmark found.** At 128 concurrent requests the first version did **284 req/s
with a 2.8 s p99** because of httpx's connection pool. With aiohttp: **2,429 req/s with a 63 ms
p99**, against 2,424 req/s for the upstream alone
([ADR 0003](docs/adr/0003-aiohttp-for-upstream-calls.md), raw runs in
[`bench/results/adr-0003`](bench/results/adr-0003/)).

### Cache

5,000 requests at temperature 0, prompts drawn Zipf(s=1) from 2,000 templates:

| Hit rate | Upstream spend saved | Hit latency p50 / p99 | Miss latency p50 / p99 |
|---|---|---|---|
| 77.1% | 77.1% | 0.51 ms / 2.30 ms | 51.6 ms / 63.0 ms |

Known gap: 1,144 upstream calls for 1,082 distinct prompts, because concurrent identical misses
both go upstream; there is no request coalescing yet. Source:
[`cache.json`](bench/results/cache.json).

### Chaos: the primary fails under load

100 requests/s for 40 s; the primary fails at t = 10 s and recovers at t = 25 s. Upstream timeout
1 s, 2 attempts per model, breaker opens after 5 failures for 5 s.

| Outage | Breaker | Client errors | p50 during outage | p99 during outage |
|---|---|---|---|---|
| Primary hangs (accepts, never answers) | on | 0 of 1,500 | 54.5 ms | 1,058 ms |
| Primary hangs | off | 0 of 1,500 | **1,055 ms** | 1,080 ms |
| Primary process killed | on | 0 of 1,500 | 54.3 ms | 61.5 ms |

A hung upstream is the worst case: without the breaker, every request waits out a timeout before
failing over (a timeout is never retried on the same model). With it, only the requests that trip the breaker, and one probe every 5 s,
pay that. Source: [`chaos.json`](bench/results/chaos.json).

CI runs a shorter version of all three on every push and fails on regressions
([`bench/check.py`](bench/check.py)).

## Evals

**Does `auto` route the right requests to the expensive model?** The labels come from outcomes,
not opinions: 60 prompts, each answered by Claude Haiku 5.5 and Claude Sonnet 5.5 through the
gateway and compared blind by GPT-4.1. A prompt "needs smart" only if the judge prefers Sonnet's
answer.

| Policy (58 scored prompts) | Quality: as good as Sonnet | Cost vs always Sonnet |
|---|---|---|
| Always Haiku | 94.8% | 4.5% |
| `auto` | 96.6% | 14.2% |
| Always Sonnet | 100% | 100% |

The honest reading: Haiku 5.5 matched Sonnet 5.5 on 55 of 58 prompts, and in 2 of the 3 it lost
the judge called both answers correct. Most of the saving comes from defaulting to the cheap model;
the rule-based router does not yet predict which prompts need Sonnet (precision 25%, recall 33%),
and a learned router trained on these labels is next
([ADR 0004](docs/adr/0004-rule-based-auto-router.md)). Two prompts were excluded for truncated
answers. Source: [`router.json`](evals/results/router.json); reproduce with `make eval-router`
(about $0.40).

The eval also caught a deployment hazard: Claude 5.5 models spend `max_tokens` on reasoning
first, and at 600 tokens 25 of 60 answers came back truncated or empty.

[ClaimBench](https://github.com/sriram369/claimbench), the sibling project, benchmarks whether
agents falsely claim they finished a task. Its [live demo](https://claimbench-lake.vercel.app/#demo)
runs real models through this gateway with its own capped client key.

## Architecture and decisions

- [DESIGN.md](DESIGN.md): goals and non-goals, the request path, failure classes, the serverless
  state problem, observability
- [Architecture decision records](docs/adr/): failure classes, shared state, aiohttp, the router,
  the cache, protecting the public demo

## Development

```shell
make setup     # .venv, dev tools, pre-commit hooks, .env
make up        # Redis and Postgres in Docker
make check     # ruff, mypy --strict, unit + integration + end-to-end tests
make bench     # every benchmark (about 8 minutes)
make help      # everything else
```

Tests use a scripted provider and a fake clock, so retries, backoff and breaker timing are
asserted exactly; integration tests run against real Redis, Postgres and HTTP upstreams; end-to-end
tests start the real gateway and kill an upstream process. CI runs lint, types, tests with
coverage, the site build and the benchmark gates on every push. The
[changelog](CHANGELOG.md) is generated from conventional commits.

## Status

v0.1. Working and measured: everything above. Not yet: streaming (rejected with a clear 400),
request coalescing, a learned router
([DESIGN.md section 8](DESIGN.md#8-future-work)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Numbers come from runs, decisions get an ADR, and commits
are small and conventional.

## License

[MIT](LICENSE)
