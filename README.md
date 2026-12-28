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
  <a href="#put-it-in-front-of-your-app">Run it</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#results">Results</a> ·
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

Switchyard is a small server between your app and models like Claude and GPT. If one stops, the next one
answers.

<p align="center">
  <a href="https://switchyard-llm.vercel.app">
    <picture>
      <source srcset="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/site-hero-dark.jpg" media="(prefers-color-scheme: dark)">
      <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/assets/site-hero.jpg" alt="A railway track leads from your app to Switchyard. The main model is frozen, so the switch leads to the backup model. The first question took 1.07 seconds. The next one, a second later, took 52.1 milliseconds" width="820" />
    </picture>
  </a>
</p>

This is a recorded test with simulated models. The main model froze for 15 seconds. All 1,500 questions
asked in that time were answered, and 107 of them had to wait about 1 second first. On the
[website](https://switchyard-llm.vercel.app) you can freeze the model yourself.

## Put it in front of your app

Start it. You need [uv](https://docs.astral.sh/uv/), a free Python tool.

```shell
uv tool install git+https://github.com/sriram369/switchyard
switchyard start
```

It asks for your [OpenRouter](https://openrouter.ai) key, one key for many AI companies' models, and stops at
$1.00 a day until you change that. **No key?** Press Enter, and it uses simulated models for free.

Then change two lines in your app. This is everything that differs between
[before and after](examples/existing_app/) in a small app that uses OpenAI's library:

```diff
-client = OpenAI()
+client = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="not-needed")
```

```diff
-        model="gpt-6-luna",
+        model="fast",
```

Going back is the same two lines.

**Every answer says where it came from.** This is a [real one](docs/evidence/fresh-agent-2026-12-10/):

```http
x-switchyard-target: openrouter/anthropic/claude-haiku-5.5
x-switchyard-cost-usd: 0.00000327
```

Exactly the same question again cost $0, because the saved answer came back. That works only if your app
asks for repeatable answers, with `temperature: 0`.

[All the ways to run it](docs/running.md): without installing, on a server, with other models, or set up by your coding
agent.

## Add it to a live app, one step at a time

Each step adds a few lines to one settings file, and [a test](tests/test_rollout.py) loads [all three](examples/rollout/).
In this example your app asks for `model="support"`.

**1. Only watch.** List the one model that you use today. Nothing can switch yet. You see what each answer
costs and what fails.

```yaml
routes:
  support:
    targets:
      - provider: openrouter
        model: openai/gpt-6-luna
        input_per_mtok: 0.10
        output_per_mtok: 0.50
```

To undo: put the two old lines back in your app.

**2. Give one feature a backup.** Add a second model to that feature's list. The rest of your app keeps its
own list and doesn't notice.

```yaml
      - provider: openrouter
        model: anthropic/claude-haiku-5.5
        input_per_mtok: 0.10
        output_per_mtok: 0.50
```

To undo: delete these lines and restart Switchyard.

**3. Set a spending limit.** Give the app a daily limit in dollars. When it is used up, new questions are
refused until the next day.

```yaml
auth:
  client_limits:
    support-app:
      daily_budget_usd: 20
```

To undo: delete these lines and restart Switchyard.

## Our own server was the slow part

We sent Switchyard 128 questions at once. It answered **284 a second**, and the slowest 1 in 100 took 2.85 s
or more, although the simulated model behind it needed 50 ms. We guessed that it had too few open
connections and allowed more. It got slower.

The cause was the library that managed those connections. With another one it answers **2,430 a second**, and the
slowest 1 in 100 dropped to 62.7 ms. A short version of this test now runs on every change, so it can't come back
unnoticed. [How we found it](docs/adr/0003-aiohttp-for-upstream-calls.md)

### What else broke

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

## What it doesn't do

- **It can't promise that the work was done.** When an AI agent says "done", Switchyard can compare that with
  what your tools answered. It doesn't see if the email arrived: for proof, look in your own system. This check is
  experimental and off by default. In a test on tasks kept out of this work, false claims fell from 65 to 46 in
  432 runs each. But 14 of those 19 fewer came from one weak model that got no task right. Without it, they went
  from 48 to 43 in 360 runs, and no improvement is shown.
  [Should you turn it on?](docs/claim-check.md#should-you-turn-it-on)
- **It doesn't make up for a weak model.** In the same test without a check, gpt-oss-20b made 29 false claims in 72
  runs, GPT-6 Luna 2 and Claude Haiku 5.5 none. If you can choose, compare models on your own tasks first. That
  choosing the model helps more than a check was not shown. [Model by model](docs/claim-check.md#model-by-model)
- **It can't switch in the middle of an answer.** If answers arrive piece by piece, the backup can only step in
  before the first piece. After that, your app gets an error.
- **It is one more server to run.** If an error now and then is fine, ask the AI company directly. If you only
  want a backup model, [OpenRouter](https://openrouter.ai/docs/guides/routing/model-fallbacks),
  [LiteLLM](https://docs.litellm.ai/docs/proxy/reliability) and
  [Portkey](https://portkey.ai/docs/product/ai-gateway/fallbacks) have that too.

## How it works

1. **Your app sends a question** to Switchyard instead of straight to one AI company. Switchyard
   holds your keys for the AI companies, so your app never has to.
2. **Asked before?** The saved answer comes back for $0. Only for an exact repeat, and only when
   your app asks for repeatable answers.
3. **New?** It asks a model. If that fails it retries short glitches, then asks a backup. A model
   that keeps failing is skipped for a while, so nobody waits on it.
4. **Your app gets the answer, and you get the cost,** filed under the app and feature that asked.

[The parts, a drawing and what happens on each kind of error](docs/how-it-works.md)

## Results

| | |
|---|---|
| **1,500 of 1,500** | questions answered while the main model was frozen for 15 seconds |
| **77%** | lower AI bill in a test where most questions were exact repeats |
| **about 0.002 seconds** | extra wait for a typical answer, in the default setup (one server, nothing else to install) |

These are lab tests on one laptop with simulated AI models, not real customers. During the freeze, the questions
that didn't wait took about 0.05 seconds.
[Every test, its raw data and the command that repeats it](docs/benchmarks.md)

Can a simple rule pick the cheap or the expensive model for you? We tested five, and none clearly beat always
taking the cheap one. So your app picks. [That test](docs/benchmarks.md#can-a-rule-pick-the-model)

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
| <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/images/v1/first-screen.png" alt="The v1 website: a headline, a paragraph of technical terms and a block of shell commands" /> | <img src="https://raw.githubusercontent.com/sriram369/switchyard/main/docs/images/v2/first-screen.png" alt="The v2 website: a railway track leads from an app to Switchyard. The main model is frozen, so the switch leads to the backup model" /> |

v1 opened with shell commands and had a live demo that spent the author's key. v2 opens with a switch that you
can operate, streams its answers and runs with your own key. [The full story](docs/v1-to-v2.md) compares them point
by point.

**Its sibling, [ClaimBench](https://github.com/sriram369/claimbench),** tests whether AI agents
(AIs that take actions, not only answer) really did what they say they did. The same person made ClaimBench and
Switchyard. The rules were set before the test, and every conversation from it is published, so you can
check us.

## Status

The latest release is 0.1.0 (v1). Streaming, `switchyard start` and
prompt caching are newer than that release and were tested with simulated models only. The claim check is newer
too, and was tested with real models by ClaimBench. Still missing: one shared call for identical questions that
arrive together
([DESIGN.md section 8](DESIGN.md#8-future-work)).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Numbers come from runs, decisions get an ADR, and commits
are small and conventional.

## License

[MIT](LICENSE)
