# All the ways to run Switchyard

[Start it and change two lines](../README.md#put-it-in-front-of-your-app) is in the README. This page has the rest.

## A look without installing

This installs nothing and uses simulated models:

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

## Your key and your money

`switchyard start` asks for your [OpenRouter](https://openrouter.ai) key and checks it. It then prints the
address for your app and a command to ask a first question.

- **Your key** stays in your computer's keychain (macOS Keychain, Windows Credential Locker, or Secret
  Service / KWallet on Linux), never in a file. Without a keychain, it is used for this run and not
  saved. `OPENROUTER_API_KEY` works too. `switchyard key remove` deletes the saved key.
- **Your money:** it stops at **$1.00 a day** until you change that with `switchyard cap 5`. Before
  each request it sets aside the highest cost that request can have, so many at once can't pass the
  cap together. [How far it can still be passed](adr/0010-local-start.md#decision-3-a-spending-cap-of-100-a-day-on-by-default).
- **Status page:** <http://127.0.0.1:8080> shows each request, the model that answered, its cost and
  its [claim check](adr/0008-claim-check.md). It never shows messages. Only programs on your
  computer can connect, and other websites in your browser are refused.

## What your app sends, and what comes back

Switchyard speaks OpenAI's Chat Completions format. An app that uses
another one, such as Anthropic's Messages API or OpenAI's Responses API, has to change more than two lines.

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

## Change the models, or give them more time

The first start writes `~/.switchyard/switchyard.yaml` with the models, prices and time limits:

| Name | First choice, then the backups | Price per million tokens, in / out | Time limit |
|---|---|---|---|
| `fast` | Claude Haiku 5.5, GPT-6 Luna, Gemini 3.5 Flash-Lite | $0.10 / $0.50 (last backup $0.30 / $2.50) | 45 s |
| `smart` | Claude Sonnet 5.6, GPT-6.2 Sol, Gemini Helium | $2 / $10 (last backup $1.50 / $7.50) | 150 s |
| `best` | Claude Opus 5.6, Gemini 4 Carbon, GPT-6.3 Astra | $4 / $20 (last backup $8 / $40) | 240 s |

Prices of 2026-12-27. [Why these models, and what `best` does to the $1 cap](adr/0011-starter-models.md).

**A new version never changes your file.** If it has a newer model list, `switchyard start` says so.
`switchyard init --config new.yaml` writes the new list to a separate file, and you copy what you want.

A model that takes longer than its limit counts as failed, may be billed anyway, and a second model is
paid too. Raise `timeout_s` for long answers, for
more thinking (`"reasoning": {"effort": "high"}`) and always when you compare models, so that a slow
answer isn't mistaken for a bad one. It must stay under half of `request_deadline_s`.

## Run it on a server

`switchyard serve` takes its keys from environment variables and asks nothing:

```shell
switchyard init                                            # writes switchyard.yaml: Claude, GPT and Gemini
export OPENROUTER_API_KEY=...                              # your own key, from https://openrouter.ai/keys
export SWITCHYARD_API_KEYS="app:$(openssl rand -hex 16)"   # the key your app must send; "app" is who pays
switchyard serve
```

The spending cap and the status page belong to `start`. For `serve`, set a daily budget for each
client key under `auth.client_limits`.

## Give it to your coding agent

Paste this into Claude Code, Cursor or Codex inside your project:

```text
Set up Switchyard in this project: read https://switchyard-llm.vercel.app/agents.md and follow it step by step.
```

[`agents.md`](agents.md) walks the agent through install, config, keys from the environment
(never hardcoded), pointing your client at the gateway, verifying with a real request, and
troubleshooting. A fresh Claude Code session with nothing but that prompt set the gateway up end to
end in under 3 minutes ([transcript](evidence/fresh-agent-2026-12-10/)). [`llms.txt`](llms.txt) indexes the docs for LLMs.

## Run it with shared state

On serverless, memory doesn't survive between requests, so the cache and breakers live in Redis
and the ledger in Postgres ([ADR 0002](adr/0002-shared-state-redis-and-postgres.md)):

```shell
git clone https://github.com/sriram369/switchyard && cd switchyard
make setup && make up            # venv + hooks, then Redis and Postgres in Docker
REDIS_URL=redis://localhost:6379/0 \
DATABASE_URL=postgresql://switchyard:switchyard@localhost:5432/switchyard \
  .venv/bin/switchyard serve --config switchyard.yaml
```

To deploy your own: any container platform (`Dockerfile`, `docker compose --profile gateway up`),
or Vercel with shared state (`api/index.py`, `vercel.json`,
[`deploy/vercel-shared.yaml`](../deploy/vercel-shared.yaml)).
