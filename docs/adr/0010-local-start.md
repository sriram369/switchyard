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

The highest cost is the prompt (one token for every 2 bytes, about double the usual) plus the longest
answer allowed. An answer has a longest length only if `max_tokens` is set, so `start` sets it to
16,000 when the app didn't. Without this, one long answer could cost over a dollar.

The numbers are in an SQLite file in `~/.switchyard`, so a restart doesn't reset them, and several
gateways on one computer share them. If the file can't be written, nothing is sent. The day ends at
midnight, local time. `switchyard cap 5` changes the cap at once, without a restart.

When the cap is reached, the answer is HTTP 402 with `spending_cap_reached`. If only the amounts on
hold are in the way, it is 429 with `spending_cap_busy`, which the OpenAI libraries try again.

**How far can it be passed?** Not by sending many requests at once. It can be passed by the difference
between the highest cost we calculated and the real one:

- the price in the config file is lower than the real price. Claude Haiku 5.5, for example, costs 5
  times as much for prompts over 100,000 tokens;
- pictures and files, which are counted as 5,000 tokens each;
- OpenRouter extras that the app asks for, such as web search or another list of models;
- a provider that ignores `max_tokens`.

The cap sees only what goes through this computer's Switchyard. The firm limit is the one that
OpenRouter lets you set [on the key itself](https://openrouter.ai/keys).

## Time limits in the starter config

A model that is silent for longer than the time limit counts as failed, may be billed anyway, and a
second model is paid too. The old limit of 25 seconds was too short. An answer that isn't streamed
must be *complete* in that time, including the thinking. Median speeds from Artificial Analysis
(read 2026-12-27):

| Model | Thinking, before the first word | Then |
|---|---|---|
| [Claude Haiku 5.5](https://artificialanalysis.ai/models/claude-haiku-5-5), medium effort (the default) | 10 s | 223 tokens/s |
| [Claude Sonnet 5.5](https://artificialanalysis.ai/models/claude-sonnet-5-5), high effort (the default) | 11 s | 142 tokens/s |
| [GPT-4.1](https://artificialanalysis.ai/models/gpt-4-1) | 2 s | 95 tokens/s |

So `fast` gets 45 seconds and `smart` 120, with 300 for the whole request. That leaves room for an
answer of about 7,000 and 15,000 tokens. A route can have its own `timeout_s`, which is new. The
price: a frozen model is noticed only after that time. Errors are still noticed at once.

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
- With the $1.00 cap, about six `smart` requests without `max_tokens` can run at once.
- On macOS, any Python script run by the same Python program can read the saved key without a
  question. The keychain protects against other apps, copies and backups, not against everything.
- On a computer shared with other people, their programs can reach 127.0.0.1 too. Set
  `SWITCHYARD_API_KEYS` there.
- A web app that calls the gateway directly from the browser is refused. Call it from the server.
