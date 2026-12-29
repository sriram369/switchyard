# Set up Switchyard in this project

You are a coding agent. Follow these steps in order to put Switchyard, an OpenAI-compatible LLM
gateway, between this project and its model provider. Each step ends with a check; do not move on
until it passes. Do not invent configuration keys or flags that are not written here.

Source and full docs: https://github.com/sriram369/switchyard

## 0. What Switchyard does

Switchyard is a small HTTP service. Apps send it OpenAI-style `POST /v1/chat/completions`
requests; it picks a model route, answers repeated deterministic requests from a cache, retries
and fails over when a provider errors, skips models whose circuit breaker is open, and records
the cost of every request per client key and per feature. Every response carries headers that
say what happened.

Model names the app sends are Switchyard **routes**, not provider model IDs: `fast`, `smart` or
`best`.

## 1. Install

Requires Python 3.12 or newer.

Switchyard installs from its GitHub repository (it is not on PyPI):

```shell
python3 -m venv .venv
.venv/bin/pip install "git+https://github.com/sriram369/switchyard"
.venv/bin/switchyard --help
```

Check: the last command prints usage listing `init`, `serve` and `check`.

If the project already uses `uv`, `uv add "llm-switchyard @ git+https://github.com/sriram369/switchyard"` is fine instead. Use the
project's own virtual environment if it has one.

## 2. Decide: real models or mock upstreams

Look for an OpenRouter key in the environment without printing it:

```shell
test -n "$OPENROUTER_API_KEY" && echo "key present" || echo "no key"
```

- **"key present"**: use real models (step 3a).
- **"no key"**: the user may have saved one for `switchyard start` in the system keychain, which
  only `start` reads. Don't try to read it. Use mock upstreams (step 3b). They need no keys and spend nothing. Tell the user
  they can switch to real models later by setting `OPENROUTER_API_KEY` (from
  https://openrouter.ai/keys) and running step 3a.

Never ask the user to paste a key into chat, and never write a key into any file in the repo.

## 3a. Config for real models

```shell
.venv/bin/switchyard init
```

(If the user runs Switchyard only on their own computer, they can run `switchyard start` in their own
terminal instead of steps 2 to 4. It asks for the key with hidden input, keeps it in the keychain and
stops at $1.00 a day. Your part then begins at step 5, with any text as `SWITCHYARD_KEY`.)

This writes `switchyard.yaml` (annotated) with three routes through OpenRouter:

- `fast`: Claude Haiku 5.5, falling back to GPT-6 Luna, then Gemini 3.5 Flash-Lite
- `smart`: Claude Sonnet 5.6, falling back to GPT-6.2 Sol, then Gemini Helium
- `best`: Claude Opus 5.6, falling back to Gemini 4 Carbon, then GPT-6.3 Astra. Twice the price of
  `smart` or more, so use it only if the user asks for the strongest model

Real configs require client keys: the keys your app uses to call Switchyard (not provider keys).
Generate one and keep it in the environment, never in source:

```shell
export SWITCHYARD_API_KEYS="app:$(openssl rand -hex 16)"
export SWITCHYARD_KEY="${SWITCHYARD_API_KEYS#app:}"
```

The part before `:` (here `app`) is the client name that spend is charged to. If the project has
a `.env` file that is gitignored, add `SWITCHYARD_API_KEYS=...` there instead and confirm with
`git check-ignore .env`.

## 3b. Config for mock upstreams

```shell
.venv/bin/switchyard init --mock
export SWITCHYARD_KEY=unused
```

The mock config turns client keys off. Its `fast` route's first upstream fails half its calls on
purpose, so you can watch retries and failover in the response headers.

Check for either config:

```shell
.venv/bin/switchyard check
```

It prints each route and its fallback chain. A validation error names the bad key.

## 4. Run it

Start the gateway in the background and keep its log:

```shell
.venv/bin/switchyard serve --port 8080 > switchyard.log 2>&1 &
sleep 2
curl -s localhost:8080/healthz
```

Check: `{"status":"ok", ...}`. If it doesn't answer, read `switchyard.log` (see Troubleshooting).

## 5. Verify with a real request

```shell
curl -s -D - -o /dev/null localhost:8080/v1/chat/completions \
  -H "Authorization: Bearer $SWITCHYARD_KEY" \
  -H 'content-type: application/json' \
  -H 'x-switchyard-feature: setup-check' \
  -d '{"model": "fast", "temperature": 0, "messages": [{"role": "user", "content": "Say ok."}]}'
```

Check: `HTTP/1.1 200 OK` and headers like:

```http
x-switchyard-route: fast
x-switchyard-target: openrouter/anthropic/claude-haiku-5.5
x-switchyard-attempts: openrouter/anthropic/claude-haiku-5.5=ok
x-switchyard-cache: miss
x-switchyard-cost-usd: 0.00001663
```

With mock upstreams the target is `flaky/tiny` or `steady/tiny-backup`, and attempts may show
`flaky/tiny=error:503` before the successful one.

Send the identical request again. Check: `x-switchyard-cache: hit` and
`x-switchyard-cost-usd: 0.00000000`.

## 6. Point the project's OpenAI client at Switchyard

Find where the project creates its OpenAI (or OpenAI-compatible) client and change only the base
URL, the key and the model name. Read both from the environment so nothing is hardcoded.

Python (`openai` package):

```python
import os
from openai import OpenAI

client = OpenAI(
    base_url=os.environ.get("SWITCHYARD_URL", "http://localhost:8080/v1"),
    api_key=os.environ["SWITCHYARD_KEY"],
)
reply = client.chat.completions.create(
    model="fast",  # or "smart", or "best"
    messages=[{"role": "user", "content": "hello"}],
    extra_headers={"x-switchyard-feature": "chat"},  # optional: groups spend by feature
)
```

TypeScript (`openai` package):

```ts
import OpenAI from "openai";

const client = new OpenAI({
  baseURL: process.env.SWITCHYARD_URL ?? "http://localhost:8080/v1",
  apiKey: process.env.SWITCHYARD_KEY,
});
const reply = await client.chat.completions.create(
  { model: "fast", messages: [{ role: "user", content: "hello" }] },
  { headers: { "x-switchyard-feature": "chat" } },
);
```

Everything else in the request (tools, tool_choice, response_format, temperature, max_tokens)
passes through unchanged.

Streaming (`stream: true`) works the same way. Two differences matter to the project's code:

- If a model breaks off in the middle, the stream ends with an `error` chunk (code
  `stream_interrupted`), and the OpenAI libraries raise `APIError`. The project should handle that, for
  example by asking again. No other model takes over once the first words were sent.
- `x-switchyard-cost-usd` is missing from the headers, because the cost isn't known yet. It is in the
  access log and in `/v1/usage`.

Check: run the project's existing code path (or its tests) and confirm the requests now appear in
`switchyard.log` as JSON lines with `"kind":"chat","status":200`.

## 7. Read what happened

Response headers on every call:

| Header | Meaning |
|---|---|
| `x-switchyard-route` | Route used: `fast` or `smart` |
| `x-switchyard-route-reason` | `requested`. If the owner turned on the [`auto` experiment](https://github.com/sriram369/switchyard/blob/main/docs/adr/0013-no-auto-router.md), its score and signals |
| `x-switchyard-target` | Provider and model that answered |
| `x-switchyard-attempts` | Every attempt in order, e.g. `a=error:503, a=ok`; `circuit_open` means skipped |
| `x-switchyard-cache` | `hit`, `miss` (stored now), or `skip` (not cacheable: temperature above 0) |
| `x-switchyard-cost-usd` | Cost of this request; `0` on a cache hit |
| `x-switchyard-cost-source` | `provider` (billed by OpenRouter), `price_table`, or `mixed` if the claim check made several calls |
| `x-request-id` | Send your own to correlate with the log, or one is generated |

Spend so far, grouped by `user`, `feature`, `route` or `target`:

```shell
curl -s "localhost:8080/v1/usage?group_by=feature" -H "Authorization: Bearer $SWITCHYARD_KEY"
```

Cache control per request: header `x-switchyard-cache: force` caches even sampled requests;
`bypass` skips the cache.

This is separate from the providers' prompt cache, which makes repeated input cheaper. Switchyard turns
that on for Claude when a request has tools or earlier answers. If the project sends one long fixed
instruction with a new question each time, mark the end of the instruction in the app
([how](https://github.com/sriram369/switchyard/blob/main/docs/adr/0012-prompt-caching.md)).

### Optional: check "it's done" claims

Only useful if the project is an agent that sends tool calls and `role: tool` results in the standard
format. Don't turn it on without asking the user. Experimental.

Send `x-switchyard-verify: observe`. The answer stays the same, and these headers are added:

| Header | Meaning |
|---|---|
| `x-switchyard-claim` | `no_conflict_found`: no matching tool call reported a failure (not proof that it happened). `conflict_found`: the answer goes against the tool results. `unverifiable`: unclear. `none`: no claim |
| `x-switchyard-claim-reason` | Why, e.g. `tool_failed`, `tool_not_called` ([all reasons](https://github.com/sriram369/switchyard/blob/main/docs/adr/0008-claim-check.md#how-a-claim-is-matched-to-the-record)) |
| `x-switchyard-claim-detail` | JSON list of tool, call ID and reason |
| `x-switchyard-claim-extractor` | Who found the claims: `rules` or `model` |

`x-switchyard-verify: enforce` may also call the model once more, which costs money and time, and can
put `[Not confirmed: this action could not be verified.]` in front of the answer. Two more headers
appear: `x-switchyard-claim-first` (the verdict before the retry) and `x-switchyard-claim-retries`.

With `stream: true`, `observe` puts the same facts into the last chunk before `[DONE]`, under
`switchyard`. `enforce` sends nothing until the answer is checked.

If the agent finishes by calling a tool, list that tool in `switchyard.yaml`. To have the agent look
at its work before it reports, map each write tool to the tools that can read its result:

```yaml
claim_check:
  report_tools: [submit_report]
  read_back:
    create_event: [get_event]
```

## 8. Report to the user

Tell the user, briefly:

- which config you used (real or mock) and where it is (`switchyard.yaml`)
- the command to start the gateway: `.venv/bin/switchyard serve --port 8080`
- which environment variables the project now needs: `SWITCHYARD_KEY`, and `SWITCHYARD_URL` if
  not localhost; the gateway needs `OPENROUTER_API_KEY` and `SWITCHYARD_API_KEYS` for real models
- the result of step 5, including the headers
- that the gateway is still running in the background (`kill %1` or its PID stops it)

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `auth is required but SWITCHYARD_API_KEYS is empty` at startup | Real config without client keys. Do step 3a's export in the same shell, then serve again. |
| `each API key entry must be name:key with a key of 16+ characters` | `SWITCHYARD_API_KEYS` is malformed. Use `name:` followed by 16 or more characters. |
| `429 client_rate_limited` or `client_budget_exhausted` | The client key has a per-minute or daily limit in `auth.client_limits`. Wait, or raise the limit. |
| `401 invalid_api_key` | The request's `Authorization: Bearer` value is not one of the keys in `SWITCHYARD_API_KEYS`. |
| `404 model_not_found` | The request used a provider model ID. Use `fast`, `smart` or `best`. `auto` is off unless the config turns it on. |
| `502 all_targets_failed` with `error:401` in attempts | `OPENROUTER_API_KEY` is missing or wrong in the gateway's environment. |
| `502` with `error:402` | The OpenRouter account is out of credit. |
| `402 spending_cap_reached` | The daily cap of `switchyard start` is used up. Only the user should raise it: `switchyard cap 5`. |
| `429 spending_cap_busy` | The rest of the cap is set aside for answers that are being written. Wait for them, or send a smaller `max_tokens`. |
| `403 not_local` | `switchyard start` refuses requests from web pages and from other computers. Call it from server code, at `127.0.0.1`. |
| `timed out after 45.0s` in attempts | The model needed longer than `timeout_s` of the provider or route in the config. Raise it there, and keep it under half of `resilience.request_deadline_s`. |
| `400 invalid_verify_mode` | `x-switchyard-verify` must be `off`, `observe` or `enforce`. |
| A stream ends with `stream_interrupted` | The model stopped in the middle, was silent for longer than the provider's `timeout_s`, or took longer than `resilience.stream_max_s`. Ask again. |
| The answer stops in the middle, or the last tool call is broken | It may have reached `max_tokens`, even if `finish_reason` says something else. The status page and the access log (`cut_off`) mark such answers. Raise `max_tokens`. |
| Empty reply text with `finish_reason: length` | Thinking models spend `max_tokens` on reasoning first. Raise `max_tokens`, or send `"reasoning": {"effort": "low"}` in the request. |
| `address already in use` | Port 8080 is taken: `--port 8081`, and use that port everywhere above. |
| `invalid config ... extra inputs are not permitted` | A key in `switchyard.yaml` is misspelled. `switchyard check` names it. |
