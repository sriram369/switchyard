# 0012. Prompt caching: turn it on for Claude, and count it correctly

Date: 2026-12-27. Status: accepted. The saving is not measured yet.

## Context

An AI agent sends its whole conversation again with every step: the instructions, the tools and
everything so far. Providers can remember the start of a prompt and charge much less for it when the
next request starts the same way. This is called **prompt caching**. It doesn't change the answer. It is
not the same as Switchyard's own cache, which gives back a whole saved answer.

Most providers do it by themselves. Claude does it only if the request has a mark
([OpenRouter](https://openrouter.ai/docs/guides/best-practices/prompt-caching),
[Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)). In a test run of
ours that was stopped early, Claude Haiku read 0% of its input from the cache, and four other models 61
to 75%.

## Decision 1: add the mark for Claude, but only when a second request is likely

Switchyard adds `"cache_control": {"type": "ephemeral"}` to the request, next to `messages`. Claude then
remembers everything up to the last message, for five minutes, and the mark moves along as the
conversation grows.

Writing to the cache costs 1.25 times the input price, and reading costs 0.05 to 0.1 times. So a mark
pays off with the first request that reads it, and costs 25% more input if none does.

| Request to a Claude model through OpenRouter | Mark |
|---|---|
| It has tools, or an earlier answer | Added. This is probably an agent or a chat, and the next step repeats it |
| One question, also with a long fixed instruction | Not added. The mark would cover the question too, which is new every time: 25% more for nothing |
| The app set any cache mark or option itself | Not added. Two lifetimes on one spot, or a fifth mark, is an error (400) |
| Switchyard's own small calls, such as the claim reader | Not added |
| Another provider than OpenRouter, or another model | Not added. `claude_cache_marks: true` in the provider's settings turns it on for a provider that understands it, and `false` turns it off |

A prompt that is too short (under 512 tokens on current Claude models) isn't cached, and that is no
error.

**An app with a long fixed instruction and a new question each time** should mark the end of the fixed
part itself. Switchyard passes it on unchanged:

```json
{"role": "system", "content": [
  {"type": "text", "text": "the long instruction", "cache_control": {"type": "ephemeral"}}
]}
```

## Decision 2: never change the start of a conversation

The cache works only if the start is identical, down to the order of the tools. Switchyard passes
messages and tools on as they came. The claim check adds its questions at the end. Tests compare the
bytes over several steps.

- `session_id` in the request body reaches OpenRouter, which then keeps a conversation with one provider.
  Without it, OpenRouter [groups requests by their first
  messages](https://openrouter.ai/docs/guides/best-practices/prompt-caching). We add none of our own,
  because we can't show that it would help. As a header (`x-session-id`) it is not passed on.
- **Failover to another model starts with an empty cache**, and so does the way back after a few minutes.
  That is the price of an answer during an outage.
- When `enforce` has asked the model to compare a read-back, the app's next request doesn't contain that
  question. Only the newest step is then written again.

## Decision 3: prices for each model, from the live list

`input_per_mtok` alone is wrong for cached input. The config now has the prices for reading, for writing,
for writing with the longer lifetime, and for long prompts, for each model. They differ too much for one
factor:

| | Read | Write | Longer lifetime | Long prompt |
|---|---|---|---|---|
| Claude Haiku 5.5 | 0.1x | 1.25x | 2x (1 hour) | 5x from 100,000 tokens |
| Claude Sonnet 5.6, Opus 5.6 | 0.05x | 1.25x | 2x (1 hour) | |
| GPT-6 Luna | 0.1x | 1.25x, unasked | 2.5x (12 hours) | 2x in, 1.5x out from 272,000 |
| GPT-6.2 Sol, GPT-6.3 Astra | 0.05x | 1.25x, unasked | 2.5x (12 hours) | 2x in, 1.5x out from 272,000 |
| Gemini Helium, Gemini 4 Carbon | 0.05x | free, [1.25x from 2027-01-12](https://aistudio.google.com/docs/caching) | | |

Read, write and long-prompt prices come from
[OpenRouter's list](https://openrouter.ai/api/v1/models) of 2026-12-27, and the 12 hours from
[OpenAI](https://developers.openai.com/api/docs/guides/prompt-caching). Google says "all Gemini 4 models"
and doesn't say if that includes Helium. We assume so. For Gemini 3.5 Flash-Lite the list has a write
price of $0.0833, which is the storage that Google adds to the input price. The config has the sum,
$0.3834, because we price written tokens instead of input tokens, not on top of them. Cached tokens count toward the length of a prompt.

- **Cost of a request.** The bill that OpenRouter reports still comes first. These prices are used when
  there is none.
- **The spending cap** ([ADR 0010](0010-local-start.md)) sets the write price aside for the whole prompt,
  the longer lifetime if the app asks for it, and the long-prompt price if the prompt could be that long.
  This closes the gap that ADR 0010 listed. For a model without cache prices in the config it uses the
  highest that any maker charges, 1.25x or 2.5x.
- **A stream that is cut off** has no token report. OpenRouter then [bills the input at its full
  price](https://openrouter.ai/docs/guides/best-practices/prompt-caching), and Switchyard counts it so.

## Decision 4: show what the provider reported, and nothing else

The status page, `GET /v1/usage` and the traces show how many input tokens came from the cache, and
what that saved: the price difference for the tokens read, minus the extra price for the tokens written.
It can be below zero after the first request of a conversation. If a provider reports nothing, the page
says "Not reported", and the field is `null`. It is never counted as zero.

The page also marks an answer that was cut off at `max_tokens`. `finish_reason` should be `length`
then, but it can't be trusted alone: in a ClaimBench run, a model stopped at exactly the 8,192 tokens
of its limit, in the middle of a list of tool calls, and the provider said `tool_calls`. So an answer
also counts as cut off when its reported tokens reach the limit that was sent. The app still receives
the provider's own `finish_reason`. An answer that ends by itself on its very last token is marked
wrongly. That is rare, and it changes no answer. If the provider reports no tokens, only `finish_reason` counts.

## Not done, on purpose

- **Shortening or summarizing the conversation, or lowering the thinking effort.** It can change answers
  without anyone knowing, and a rewritten history also loses the cache.
  [How to spend less](../spend-less.md) says what users can choose themselves.
- **A mark for the longer lifetime.** It costs twice the input price. Only the app knows if its users
  come back after five minutes.
- **Passing on Anthropic's `block_binding` setting and beta header.** OpenRouter documents them [for its
  Messages API](https://openrouter.ai/docs/cookbook/evaluate-and-optimize/model-migrations/claude-5-5),
  and not for Chat Completions, which Switchyard speaks. No request header of the app is passed on.

## Consequences

- An agent that stops after a single step pays 25% more for the input of that step.
- The cap sets more aside for prompts than before, up to five times as much for a prompt over about
  50,000 tokens on Haiku, because the size is counted high.
- **The saving is not measured.** Until it is, neither the README nor the site claims one.
- Prices change. The date is in the config file, and OpenRouter's bill comes first.
