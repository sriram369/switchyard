# 0011. The models in the starter config

Date: 2026-12-27. Status: accepted.

## Context

`switchyard start` and `switchyard init` write a config with models, prices and time limits. The first
list was behind: `smart` used Claude Sonnet 5.5 with GPT-4.1 as backup, and `fast` fell back to
Gemini 3.1 Flash-Lite and DeepSeek V3.2.

## Decision

The newest good model of each maker, three different makers in each route, and only models that can call
tools on every provider that [OpenRouter lists](https://openrouter.ai/api/v1/models) for them. IDs
and prices were checked there and on the makers' own pages on 2026-12-27
([Anthropic](https://platform.claude.com/docs/en/models/overview),
[OpenAI](https://developers.openai.com/api/docs/models), [Google](https://aistudio.google.com/docs/models)).

| Route | Model | $ per million tokens, in / out | First word after | Then | Tokens within the time limit |
|---|---|---|---|---|---|
| `fast`, 45 s | [Claude Haiku 5.5](https://artificialanalysis.ai/models/claude-haiku-5-5) | 0.10 / 0.50 | 10 s | 223/s | 7,800 |
| | [GPT-6 Luna](https://artificialanalysis.ai/models/gpt-6-luna-medium) | 0.10 / 0.50 | 5 s | 120/s | 4,800 |
| | [Gemini 3.5 Flash-Lite](https://artificialanalysis.ai/models/gemini-3-5-flash-lite) | 0.30 / 2.50 | 5 s | 315/s | 12,700 |
| `smart`, 150 s | [Claude Sonnet 5.6](https://artificialanalysis.ai/models/claude-sonnet-5-6-medium) | 2 / 10 | 8 s | 156/s | 22,000 |
| | [GPT-6.2 Sol](https://artificialanalysis.ai/models/gpt-6-2-sol-medium) | 2 / 10 | 3 s | 65/s | 9,500 |
| | [Gemini Helium](https://artificialanalysis.ai/models/gemini-helium) | 1.50 / 7.50 | 8 s | 221/s | 31,000 |
| `best`, 240 s | [Claude Opus 5.6](https://artificialanalysis.ai/models/claude-opus-5-6-medium) | 4 / 20 | 10 s | 122/s | 28,000 |
| | [Gemini 4 Carbon](https://artificialanalysis.ai/models/gemini-4-carbon) | 4 / 20 | 24 s | 85/s | 18,000 |
| | [GPT-6.3 Astra](https://artificialanalysis.ai/models/gpt-6-3-astra-medium) | 8 / 40 | 3 s | 50/s | 11,800 |

Speeds are from Artificial Analysis, measured on each maker's own API with the default thinking effort
(for Helium, medium). "First word" includes the thinking. The last column is our calculation. It
applies to answers that aren't streamed. With streaming, only a pause may not be longer than the limit.

The limits are a compromise. A higher one helps long answers, and makes people wait longer for a
frozen model. GPT needs more than the limit for the longest answers: raise `timeout_s` or stream them.
The whole request may take 540 seconds, just under the 10 minutes after which OpenAI's own library
gives up.

## A third route, `best`

Some work is worth the strongest models. `best` is only used when an app asks for it by name.

**Order.** Gemini 4 Carbon comes before GPT-6.3 Astra because Astra costs twice as much. If Opus times
out, its highest cost stays counted, and the next hold for Astra might not fit under the cap.

**With the $1.00 cap** of [ADR 0010](0010-local-start.md), and 16,000 tokens as the longest answer when
the app sets no `max_tokens`:

| Price per million tokens out | Set aside for each answer, plus the prompt | At the same time |
|---|---|---|
| $0.50 (Haiku, Luna) | $0.008 | about 120 |
| $10 (Sonnet, Sol) | $0.16 | 6 |
| $20 (Opus, Carbon) | $0.32 | 3 |
| $40 (Astra) | $0.64 | 1 |

A long conversation adds its prompt: 100,000 tokens cost $0.40 with Opus, and more is set aside, because
the prompt is counted high. So an agent that works with `best` needs a higher cap, for example
`switchyard cap 10`, or a lower `max_tokens`. Thinking counts toward `max_tokens` too. If 16,000 isn't
enough, the answer stops with `finish_reason: "length"`.

## What these models don't do

- **`temperature` has no effect**, except with Gemini. OpenRouter [leaves out what a model doesn't
  know](https://openrouter.ai/docs/guides/routing/provider-selection). Switchyard still reads it:
  `temperature: 0` means that an exact repeat may get the saved answer.
- **The Claude models can't be forced to call a tool.** For all of them, OpenRouter lists `tool_choice`
  as `auto` or `none`, not `required` or one named tool. The documentation doesn't say if such a
  request fails or if the choice is ignored. If it fails, Switchyard asks the next model, and the
  others can do it. We have not tried it.
- **They always think**, except Haiku and Luna, where it can be turned off.

## An existing config is kept

The list has a number in a comment. `switchyard start` compares it with the list that this version
brings, and says if there is a newer one. It never changes the file, because the user may have edited
it. `switchyard init --config new.yaml` writes the new list next to it.

## Not chosen

- **DeepSeek V4.1 Flash** has the lowest list price, but about 60 providers offer it at $0.02 to $0.90
  per million tokens in. One price in the config would be wrong for most of them, and the cap needs it.
- **Claude Fable 5.2** ($8 / $40) as the first choice of `best`. It costs twice as much as Opus, and
  Anthropic recommends starting with Opus for most work.
- **Gemini 3.8 Flash**, which Google now calls its previous generation. Its price doubles on 2027-01-01.

## Consequences

- Not tried with real calls yet. The IDs, prices and settings come from the live list and documents.
- The published benchmarks and evals keep their numbers, and the models that they were measured with.
- `evals/gateway.yaml` keeps those models too, so that the results can be reproduced.
- This list will be old in a few months. The date is in the file.
