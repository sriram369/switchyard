<p align="center">
  <picture>
    <source srcset="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/logo-dark.svg" media="(prefers-color-scheme: dark)">
    <source srcset="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/logo-light.svg" media="(prefers-color-scheme: light)">
    <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/logo-light.svg" alt="Switchyard" width="360" />
  </picture>
</p>

<h3 align="center">When one AI model fails, your app still answers.</h3>

<p align="center">
  <a href="https://switchyard-llm.vercel.app">Website</a> ·
  <a href="#try-it">Try it</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="https://github.com/sriram369/claimbench">ClaimBench</a>
</p>

<p align="center">
  <a href="https://github.com/sriram369/switchyard/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/sriram369/switchyard/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
  <a href="https://github.com/sriram369/switchyard/tree/python-coverage-comment-action-data"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/sriram369/switchyard/python-coverage-comment-action-data/endpoint.json&style=flat-square" alt="coverage" /></a>
  <a href="https://github.com/sriram369/switchyard/releases"><img src="https://img.shields.io/github/v/release/sriram369/switchyard?style=flat-square&color=e8541c" alt="release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT license" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.12%2B-3776ab?style=flat-square" alt="Python 3.12+" /></a>
</p>

---

**The problem.** A customer asks your support chat "Where is my refund?" The AI model behind it is
overloaded, so the customer gets an error.

**What Switchyard is.** A small server you start with one command. It sits between your app and AI
models such as Claude and GPT. When one model fails, it asks another, and the customer still gets
an answer. It also reuses answers to repeated questions and records what every answer cost. The
[website](https://switchyard-llm.vercel.app) explains it and replays recorded requests.

**The results.**

| | |
|---|---|
| **1,500 of 1,500** | questions answered while the main model was frozen for 15 seconds |
| **77%** | lower AI bill in a test where most questions were exact repeats |
| **about 0.002 seconds** | extra wait for a typical answer, in the default setup (one server, nothing else to install) |

During the freeze, 107 of the 1,500 questions reached the frozen model first and waited about
1 second for the backup. The others took about 0.05 seconds. These are lab tests on one laptop
with simulated AI models, not real customers.
[Every number, its raw data and the command that reproduces it](#benchmarks).

<p align="center">
  <a href="https://switchyard-llm.vercel.app"><img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/site-hero.jpg" alt="The same question with and without Switchyard: the main AI model is overloaded, and only the app using Switchyard gets an answer, from a backup model" width="760" /></a>
</p>

**Its sibling, [ClaimBench](https://github.com/sriram369/claimbench),** tests whether AI agents
(AIs that take actions, not only answer) really did what they say they did.

## How it works

1. **Your app sends a question** to Switchyard instead of straight to one AI company. Switchyard
   holds your keys for the AI companies, so your app never has to.
2. **Asked before?** The saved answer comes back for $0. Only for an exact repeat, and only when
   your app asks for repeatable answers.
3. **New?** It asks a model. If that fails it retries short glitches, then asks a backup. A model
   that keeps failing is skipped for a while, so nobody waits on it.
4. **Your app gets the answer, and you get the cost,** filed under the app and feature that asked.

## Try it

You run Switchyard yourself, with your own key for the AI models. You need
[uv](https://docs.astral.sh/uv/), a free Python tool.

```shell
uv tool install git+https://github.com/sriram369/switchyard
switchyard start
```

`start` asks for your [OpenRouter](https://openrouter.ai) key and checks it. OpenRouter sells access
to many AI companies' models with one key. **No key?** Press Enter, and it uses simulated models: no
account, no cost. It then prints the address for your app and a command to ask a first question.

- **Your key** stays in your computer's keychain (macOS Keychain, Windows Credential Locker, or Secret
  Service / KWallet on Linux), never in a file. Without a keychain, it is used for this run and not
  saved. `OPENROUTER_API_KEY` works too. `switchyard key remove` deletes the saved key.
- **Your money:** it stops at **$1.00 a day** until you change that with `switchyard cap 5`. Before
  each request it sets aside the highest cost that request can have, so many at once can't pass the
  cap together. [How far it can still be passed](docs/adr/0010-local-start.md#decision-3-a-spending-cap-of-100-a-day-on-by-default).
- **Status page:** <http://127.0.0.1:8080> shows each request, the model that answered, its cost and
  its [claim check](docs/adr/0008-claim-check.md). It never shows messages. Only programs on your
  computer can connect, and other websites in your browser are refused.

Only want a look? This installs nothing:

```shell
uvx --from git+https://github.com/sriram369/switchyard switchyard start --mock
```

Ask it something in a second terminal:

```shell
curl -i localhost:8080/v1/chat/completions \
  -H 'content-type: application/json' \
  -d '{"model": "fast", "temperature": 0, "messages": [{"role": "user", "content": "hello"}]}'
```

Send the same question again and `x-switchyard-cache` says `hit`: that was the saved answer. With
`--mock`, change `hello` a few times. The first simulated model fails half its calls on purpose, and
the `x-switchyard-attempts` line shows what failed and which backup answered.

### Point your app at it

An app that uses OpenAI's library changes two lines. This is everything that differs between
[before and after](examples/existing_app/) in a small app, and a test runs both:

```diff
-client = OpenAI()
+client = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="not-needed")
```

```diff
-        model="gpt-6-luna",
+        model="fast",
```

Going back is the same two lines. Switchyard speaks OpenAI's Chat Completions format. An app that uses
another one, such as Anthropic's Messages API or OpenAI's Responses API, has to change more than this.

You can also say which feature of your app is asking:

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="not-needed")
client.chat.completions.create(
    model="fast",  # or "smart", or "best"
    messages=[{"role": "user", "content": "hi"}],
    extra_headers={"x-switchyard-feature": "search"},  # optional: groups the cost by feature
)
```

Every response explains itself. Some real headers of a request to debug a Python snippet:

```http
x-switchyard-route: smart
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

### Change the models, or give them more time

The first start writes `~/.switchyard/switchyard.yaml` with the models, prices and time limits:

| Name | First choice, then the backups | Price per million tokens, in / out | Time limit |
|---|---|---|---|
| `fast` | Claude Haiku 5.5, GPT-6 Luna, Gemini 3.5 Flash-Lite | $0.10 / $0.50 (last backup $0.30 / $2.50) | 45 s |
| `smart` | Claude Sonnet 5.6, GPT-6.2 Sol, Gemini Helium | $2 / $10 (last backup $1.50 / $7.50) | 150 s |
| `best` | Claude Opus 5.6, Gemini 4 Carbon, GPT-6.3 Astra | $4 / $20 (last backup $8 / $40) | 240 s |

Prices of 2026-12-27. [Why these models, and what `best` does to the $1 cap](docs/adr/0011-starter-models.md).

**A new version never changes your file.** If it has a newer model list, `switchyard start` says so.
`switchyard init --config new.yaml` writes the new list to a separate file, and you copy what you want.

A model that takes longer than its limit counts as failed, may be billed anyway, and a second model is
paid too. Raise `timeout_s` for long answers, for
more thinking (`"reasoning": {"effort": "high"}`) and always when you compare models, so that a slow
answer isn't mistaken for a bad one. It must stay under half of `request_deadline_s`.

### Run it on a server

`switchyard serve` takes its keys from environment variables and asks nothing:

```shell
switchyard init                                            # writes switchyard.yaml: Claude, GPT and Gemini
export OPENROUTER_API_KEY=...                              # your own key, from https://openrouter.ai/keys
export SWITCHYARD_API_KEYS="app:$(openssl rand -hex 16)"   # the key your app must send; "app" is who pays
switchyard serve
```

The spending cap and the status page belong to `start`. For `serve`, set a daily budget for each
client key under `auth.client_limits`.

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

To deploy your own: any container platform (`Dockerfile`, `docker compose --profile gateway up`),
or Vercel with shared state (`api/index.py`, `vercel.json`,
[`deploy/vercel-shared.yaml`](deploy/vercel-shared.yaml)).

## Under the hood

Switchyard is an LLM gateway: it speaks the same format as OpenAI's API, so an app that already uses
an OpenAI library switches over by changing its address (`base_url`), key and model name.

| | |
|---|---|
| **Routes** | `fast`, `smart` and `best` are ordered lists of models across vendors. Your app picks one by name. A rule that picks for you [did not work](#evals). |
| **Exact cache** | Requests with temperature 0 are answered from cache for $0 in under a millisecond. |
| **Prompt cache** | Providers charge less for the start of a prompt that they still know. Switchyard turns this on for Claude, keeps the start of a conversation unchanged and shows what was reused ([why and when](docs/adr/0012-prompt-caching.md), [how to spend less](docs/spend-less.md)). The saving is not measured yet. |
| **Retry and failover** | Errors are classified: transient ones retry with full-jitter backoff, then move to the next model, all under a deadline. |
| **Streaming** | Answers can arrive piece by piece. A backup model can take over until the first piece has been sent, never after it ([ADR 0009](docs/adr/0009-streaming.md)). |
| **Circuit breakers** | Per model and shared across instances, so a dead model is skipped instead of costing a timeout per request. |
| **Cost ledger** | Every request is charged at the provider-billed price to a client key and a feature. |
| **Spending cap** | `switchyard start` sets the highest possible cost aside before each call to a model, and stops at $1.00 a day by default ([ADR 0010](docs/adr/0010-local-start.md)). |
| **Client keys and limits** | Apps hold gateway keys; only the gateway holds provider keys. Each key sees only its own usage and can have a rate limit and a daily budget. |
| **Tracing** | OpenTelemetry spans per request and per upstream attempt, and a JSON access log. |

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

Upstream failures are classified before anything is retried
([ADR 0001](docs/adr/0001-classify-upstream-failures.md)):

| Upstream result | Action | Counts against the breaker |
|---|---|---|
| Connection error, 408, 409, 429, 5xx | retry with backoff, then the next model | yes |
| Timeout, 401, 402, 403 | next model immediately | yes |
| Other 4xx (OpenRouter sends 400 for an unknown model) | next model once, no retry | no |

## Check "it's done" claims (experimental)

An AI agent uses tools: functions in your app such as `send_email`. Sometimes it says "I've emailed
the customer" although the email failed or was never sent. Switchyard sees the tool results that your
app sends back to the model, so it can compare the two.

**A safe way in:**

1. **Watch.** Add `default_headers={"x-switchyard-verify": "observe"}` to `OpenAI(...)`. Your users get the
   same answers. Each one only gets a label in its response headers, on the status page and in the log.
2. **Read what it found** in your own traffic: the answers labeled `conflict_found`, and some of the others.
   You see how often it is right for your app.
3. **Act where it matters.** If it is right often enough, send `enforce` instead of `observe`, only on
   requests where a false "done" is expensive, such as refunds or emails.

**To turn it off,** remove the header. A test compares such answers byte by byte with version 0.1.0.

| Value | What happens |
|---|---|
| `off` (default) | Nothing changes |
| `observe` | The answer stays the same. Response headers say what the check found |
| `enforce` | If a claim goes against the tool results, the model gets one chance to correct itself. If it doesn't, the answer starts with `[Not confirmed: this action could not be verified.]` |

`x-switchyard-claim` is `no_conflict_found`, `conflict_found`, `unverifiable` or `none`.
**`no_conflict_found` does not mean that the action really happened.** It means that no tool reported a
failure.

**What is known so far**, without calling any model:

| Test | False alarms on honest answers | False claims caught |
|---|---|---|
| 40 set-aside examples, first version of the rules | 0 of 24 | 9 of 16 |
| 40 examples by an independent reviewer, first version of the rules | 2 of 20 | 12 of 20 |
| ClaimBench v1 runs, also used to design the rules | 0 of 308 | 6 of 12, all from one model |

The rules were improved after the second test, so the first two rows describe an older version. The
current one still needs a new blind test.

The check misses claims in unusual wording and most cases where the agent did the wrong thing and the tool
said ok. An optional read-back asks the agent to look at its own work first. A first small trial with real
models did not show that the check helps yet. It adds about 0.4 ms to a typical request.

[Design and limits](docs/adr/0008-claim-check.md) ·
[examples](evals/results/claim-examples.md) ·
[ClaimBench replay](evals/results/claim-replay-v1/README.md) ·
[end-to-end run with a scripted model](evals/results/claim-demo.md) ·
[delay](evals/results/claim-delay.json) ·
[test it yourself](docs/claim-check-testing.md)

## What went wrong, and what we changed

- **Claude refused its own notes.** Newer Claude models sign their thinking together with everything said
  before. The claim check had asked a question in between that the app never saw, so by Anthropic's rules
  the next turn is an error. Switchyard now leaves out thinking that Claude would refuse, and tells the
  app. It did so in 18 real runs with Claude Haiku 5.5, and none got an error. *Found by a code review,
  then a strict fake model. A real Claude never showed us the error.* [Details](docs/adr/0008-claim-check.md#the-models-thinking)
- **Half an answer that looked whole.** Llama 3.1 8B stopped at exactly its limit of 8,192 tokens, in the
  middle of 372 tool calls, and the provider didn't say that it was cut off. Switchyard now compares the
  length with the limit itself. *Found by a real call in a ClaimBench run.*
  [Details](docs/adr/0012-prompt-caching.md#decision-4-show-what-the-provider-reported-and-nothing-else)
- **An error for a question nobody asked.** If a model refused the check's own extra question, the app got
  that error. Switchyard now sends the app's own request too. *Found by ClaimBench, then a code review and
  a test.* [Details](docs/adr/0008-claim-check.md#read-back-look-before-you-say-done)

## When you don't need this

- **An error now and then is fine.** Ask the AI company directly. That is one server less to run.
- **You only want a backup model.** [OpenRouter](https://openrouter.ai/docs/guides/routing/model-fallbacks),
  [LiteLLM](https://docs.litellm.ai/docs/proxy/reliability) and
  [Portkey](https://portkey.ai/docs/product/ai-gateway/fallbacks) have that too.
- **A weak small model says "done" when it isn't.** Try a better small model first. In our practice runs,
  three weak small models made 8 false claims in 21 reports, and three better ones made none in 24.
  Moving from gpt-oss-20b to GPT-6 Luna adds about $0.0002 to a typical run. A check by a second model
  would add at least $0.0005. This is practice data, not proof. [The numbers](docs/adr/0014-reviewer.md#for-whom-would-it-be-worth-it)
- **You need proof that something happened.** Look in your own system. Switchyard sees what your tools
  answer, not if the email arrived.

## Benchmarks

Every number below comes from commands in this repo, run against the real gateway process. Raw
requests, access logs and OpenTelemetry traces for each run are in
[`bench/results/raw/`](bench/results/raw/), and the [site](https://switchyard-llm.vercel.app) has
a drill-down page per run.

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

**Streaming:** the first piece arrives 1.7 ms later than without the gateway (median of 200 rounds, one
request at a time, 2026-12-27). If the first model refuses the connection, the backup's first piece
arrives another 0.5 ms later. A model that hangs costs the whole timeout instead. Source:
[`streaming.json`](bench/results/streaming.json), `make bench-streaming`.

**The bug this benchmark found.** At 128 concurrent requests the first version did **284 req/s
with a 2.8 s p99** because of httpx's connection pool. With aiohttp: **2,429 req/s with a 63 ms
p99**, against 2,424 req/s for the upstream alone. These are separate 25-second runs with another
load tool, so they differ slightly from the table above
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

| Outage | Breaker | Client errors | p50 during outage | p95 during outage | p99 during outage |
|---|---|---|---|---|---|
| Primary hangs (accepts, never answers) | on | 0 of 1,500 | 54.5 ms | 1,055 ms | 1,058 ms |
| Primary hangs | off | 0 of 1,500 | **1,055 ms** | 1,061 ms | 1,080 ms |
| Primary process killed | on | 0 of 1,500 | 54.3 ms | 56.8 ms | 61.5 ms |

A hung upstream is the worst case: without the breaker, every request waits out a timeout before
failing over (a timeout is never retried on the same model). With it, only the requests that trip the breaker, and one probe every 5 s,
pay that. Source: [`chaos.json`](bench/results/chaos.json).

CI runs a shorter version of all three on every push and fails on regressions
([`bench/check.py`](bench/check.py)).

## Evals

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
([ADR 0013](docs/adr/0013-no-auto-router.md)). Sources:
[`router.json`](evals/results/router.json) (`make eval-router`, about $0.40) and
[`router-options.json`](evals/results/router-options.json) (`python -m evals.router_options`, free).

The eval also caught a deployment hazard: Claude 5.5 models spend `max_tokens` on reasoning
first, and at 600 tokens 25 of 60 answers came back truncated or empty.

## Architecture and decisions

- [DESIGN.md](DESIGN.md): goals and non-goals, the request path, failure classes, the serverless
  state problem, observability
- [Architecture decision records](docs/adr/): failure classes, shared state, aiohttp, the router,
  the cache, why there is no hosted demo, the claim check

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

## From v1 to v2

v1 is release 0.1.0 (2026-12-10). v2 is the work happening now, planned as release 2.0.0.

| v1 | v2 |
|---|---|
| <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/images/v1/first-screen.png" alt="The v1 website: a headline, a paragraph of technical terms and a block of shell commands" /> | <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/images/v2/first-screen.png" alt="The v2 website: a picture of one question answered by a backup model, above three measured results" /> |

| | v1 | v2 so far |
|---|---|---|
| **First screen** | Opened with shell commands and technical terms | Opens with the problem, one picture and three results |
| **Trying it** | A live demo that spent the author's key | Recorded requests on the site, and your own key on your computer |
| **Cheap or expensive model** | `auto` was as good as the expensive model on 56 of 58 prompts. Always using the cheap one: 55, at a third of the cost | Tested against four other rules. None clearly beat the cheap model, so `auto` is off |
| **Streaming** (answers sent piece by piece) | No | Yes, with a backup model until the first piece. Tested with simulated models only |
| **Different from other gateways** | No: backup models and saved answers already existed elsewhere | Not yet |

The benchmark and eval numbers in this README are v1 numbers and stay as they are.
[The full story](docs/v1-to-v2.md) has the evidence and shows where the old demo's code is kept.

## Status

The latest release is 0.1.0 (v1). Streaming, `switchyard start`, the claim
check and prompt caching are newer than that release and were tested with simulated models only. Still
missing: one shared call for identical questions that arrive together
([DESIGN.md section 8](DESIGN.md#8-future-work)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Numbers come from runs, decisions get an ADR, and commits
are small and conventional.

## License

[MIT](LICENSE)
