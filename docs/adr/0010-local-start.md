# 0010. `switchyard start`: the key, the local page and the spending cap

Date: 2026-12-27. Status: accepted.

## Context

Until now a new user had to write a config, set two environment variables and start a server before
the first real answer. `switchyard start` does this in one command. It handles a key that can spend
money, on a computer where other programs run and where a browser has other websites open. So three
things must be settled first: where the key is kept, who can reach the server, and how much it can
spend.

`switchyard serve` stays as it is. It is for servers, with keys from environment variables.

## Decision 1: the key is kept in the system keychain

- It is typed or pasted with hidden input, so it is in no shell history. It is checked with
  [OpenRouter's key endpoint](https://openrouter.ai/docs/api/reference/limits), which is free and
  calls no model. Only a key that works is saved.
- It is saved with the [keyring](https://pypi.org/project/keyring/) library in the macOS Keychain,
  Windows Credential Locker, or Secret Service / KWallet on Linux. Other backends are refused,
  because some of them write plain text. A backend that the user names in `PYTHON_KEYRING_BACKEND`
  is accepted, except the plain text ones of `keyrings.alt`.
- **No keychain** (a server, a container): the key is used for this run and not saved. The program
  says so. There is no fallback to a file.
- An environment variable wins over a saved key, and is never saved.
- A key is saved for one host and sent only there, over HTTPS (or to this computer). A config file
  from somewhere else can't collect the saved key by naming another address.
- `start` doesn't read `switchyard.yaml` from the current folder, for the same reason.
- `switchyard key` says if a key is saved, never which. `switchyard key remove` deletes it.

## Decision 2: only this computer, and no other website

`start` listens on 127.0.0.1 and has no option to change that. This alone doesn't stop a website that
is open in the browser: it can send requests to 127.0.0.1, or point its own domain name there
([DNS rebinding](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)). Every
request, to every path, must therefore pass three checks:

| Check | What it stops |
|---|---|
| `Host` is 127.0.0.1, localhost or [::1], with our port | A website whose domain name points to this computer |
| `Origin`, if sent, is our own page | Requests from the scripts and forms of other websites. Browsers always send it with POST |
| `Sec-Fetch-Site`, if sent, is `same-origin` or `none` | The rest, such as images and links on other websites |

Programs such as the OpenAI libraries send neither of the last two, so they work. No CORS header is
ever sent. The page can't be put in a frame, loads nothing from the internet and runs no inline
script. FastAPI's `/docs` page is off, because it loads scripts from another server.

The status page shows model, cost, time, saved answers, failovers and claim verdicts. It never shows
messages, answers or keys: they are not collected for it.

There is no client key by default, so that an app has one line to change. Any program on this
computer can use the gateway, up to the cap. If `SWITCHYARD_API_KEYS` is set, client keys are required.

## Decision 3: a spending cap of $1.00 a day, on by default

The limit in `auth.client_limits` checks what was spent *before* a request, so many requests at once
can all pass. It also forgets everything on a restart. The cap works differently:

1. **Hold.** Before each call to a model, retries and claim checks included, the highest cost it can
   have is set aside. If that doesn't fit under the cap, nothing is sent.
2. **Settle.** When the real cost is known, it replaces the amount on hold.
3. **Unknown stays at the highest cost.** If a call times out, the client hangs up or the program is
   killed, the provider may still bill it. The amount on hold then stays counted.

The highest cost is the prompt (one token for every 2 bytes, about double the usual, and 1,000 more if
the request has tools) plus the longest answer allowed. An answer has a longest length only if
`max_tokens` is set, so `start` sets it to 16,000 when the app didn't. Without this, one long answer
could cost over a dollar.

The numbers are in an SQLite file in `~/.switchyard`, so a restart doesn't reset them, and several
gateways on one computer share them. If the file can't be written, nothing is sent. The day ends at
midnight, local time. `switchyard cap 5` changes the cap at once, without a restart.

When the cap is reached, the answer is HTTP 402 with `spending_cap_reached`. If only the amounts on
hold are in the way, it is 429 with `spending_cap_busy`, which the OpenAI libraries try again.

**How far can it be passed?** Not by sending many requests at once. It can be passed by the difference
between the highest cost we calculated and the real one:

- the price in the config file is lower than the real price. (Higher prices for long prompts and for
  writing to a prompt cache are part of the highest cost since [ADR 0012](0012-prompt-caching.md));
- a prompt with more than one token for every 2 bytes. We measured it on 2026-12-29, with nine models
  and 31 requests ([below](#measured-with-real-models)). Leaving out the text that Claude adds for tools,
  the highest was 72% of that. Text that is unusually hard to cut, such as long random codes, is not tested;
- pictures and files, which are counted as 5,000 tokens each;
- OpenRouter extras that the app asks for, such as web search or another list of models, and ready-made
  tools of the model's maker, which can add thousands of tokens;
- a provider that ignores `max_tokens`.

The cap sees only what goes through this computer's Switchyard. The firm limit is the one that
OpenRouter lets you set [on the key itself](https://openrouter.ai/keys).

### Measured with real models

`evals/real_check.py` compares the real size of every prompt with the size that the cap assumed
([result](../../evals/results/real-check.json), 2026-12-29). For two models, the cap had assumed too
little. `prompt_sizes` in the result is the real size as a share of the assumed one, at its highest:

| Model | Share | Real tokens | Assumed then | Assumed now |
| --- | ---: | ---: | ---: | ---: |
| Claude Haiku 5.5 | 1.74 | 413 | 238 | 1,238 |
| Claude Opus 5.6 | 1.58 | 472 | 298 | 1,298 |
| The other seven | 0.38 to 0.77 | | | |

Both were short requests with a tool. As soon as a request has tools, Anthropic [adds a text of its
own](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview#pricing): 285 tokens for
Opus 5.6, 286 for Haiku 5.5, and at most 804 for any model listed there (Opus 4.7, when a tool call is
forced). So the cap now adds 1,000 tokens to every request with tools. That is for every model, because
the other makers don't say how much they add.

No call in that run cost more than was set aside; the highest reached 64% of it, because no answer used its
full length. If one had, the old cap could have been passed by up to $0.0009 with Opus and $0.00002 with Haiku
for each call.

## Time limits in the starter config

A model that is silent for longer than the time limit counts as failed, may be billed anyway, and a
second model is paid too. The old limit of 25 seconds was too short. An answer that isn't streamed
must be *complete* in that time, including the thinking. So the limits come from measured speeds, and
a route can have its own `timeout_s`, which is new. [ADR 0011](0011-starter-models.md) has the numbers.
The price: a frozen model is noticed only after that time. Errors are still noticed at once.

With streaming, thinking counts as progress when the provider sends it.
[OpenRouter sends summaries of it for Claude](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens-providers).
For Gemini its documentation doesn't say, and with `"reasoning": {"exclude": true}` nothing is sent.

## Options not taken

1. **A key file that only the user can read.** Backups and sync tools copy it, and any program can
   read it without being asked.
2. **A password for the status page.** The three checks stop websites. Another program of the same
   user could read the password too.
3. **Stop a stream when the cap is reached.** The user would pay for half an answer.
4. **Refuse requests without `max_tokens`.** Most apps don't set it.
5. **Count unknown costs by the time that has passed.** Closer to the truth, but Google's models, for
   one, [go on after a hang-up](https://openrouter.ai/docs/api/reference/streaming).

## Consequences

- A few cut-off answers can use up the cap, although they cost less. The page shows them separately.
- With the $1.00 cap, about six `smart` requests without `max_tokens` can run at once, and three
  `best` ones.
- On macOS, any Python script run by the same Python program can read the saved key without a
  question. The keychain protects against other apps, copies and backups, not against everything.
- On a computer shared with other people, their programs can reach 127.0.0.1 too. Set
  `SWITCHYARD_API_KEYS` there.
- A web app that calls the gateway directly from the browser is refused. Call it from the server.
