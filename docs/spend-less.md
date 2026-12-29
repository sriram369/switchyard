# How to spend less

What Switchyard does by itself, and what only you can decide. Every claim links to its source. None of
these savings has been measured with Switchyard yet.

## What happens by itself

- **An exact repeat is free**, if the request has `temperature: 0`. Switchyard gives the saved answer.
- **Claude's prompt cache is turned on** in conversations and for requests with tools
  ([ADR 0012](adr/0012-prompt-caching.md)). The other makers in the starter config have theirs on already.
- **A daily cap** stops `switchyard start` at $1.00, until you change it.

The status page at <http://127.0.0.1:8080> shows how much of the input came from a cache.

## What you can do

**1. Put the text that stays the same first, and the text that changes last.** A cache only helps up to
the first difference. [Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-caching):
"Place static content (tool definitions, system instructions, context, examples) at the beginning of your
prompt." A date or a user's name in the first line of the instructions means that nothing is reused.
Tools come before everything else, so keep their order too.

**2. Mark a long fixed instruction yourself**, if each request is one new question. Switchyard leaves these
requests alone, because it can't see where your fixed part ends.
[How to do it](adr/0012-prompt-caching.md#decision-1-add-the-mark-for-claude-but-only-when-a-second-request-is-likely).

**3. Don't rewrite the history.** Shortening or summarizing earlier messages makes the prompt smaller, but
everything after the change is charged at full price again. It can still pay off in a very long
conversation. Do it seldom and in one go.

**4. Send fewer tools.** Every tool's description is input, in every step. If you have many, look at tool
search: the model gets a search tool and loads only what it needs. Anthropic says that five common servers
(GitHub, Slack, Sentry, Grafana, Splunk) take [about 55,000 tokens before Claude does any
work](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool), and that tool search
"typically reduces this by over 85 percent". It suggests it from 10 tools on.

**5. Choose the model by name.** `fast` costs a twentieth of `smart` per token. Try your own work on
`fast` first.

**6. Ask for less thinking when the work is easy**: `"reasoning": {"effort": "low"}`. Thinking is charged
as output, the most expensive kind. Anthropic describes low effort as ["significant token savings with some
capability reduction"](https://platform.claude.com/docs/en/build-with-claude/effort), so check the
answers. Choose it at the start: a change in the middle of a conversation can lose the cache.

**7. Use batches for work that can wait a day.** [Anthropic](https://platform.claude.com/docs/en/build-with-claude/batch-processing)
and [OpenAI](https://developers.openai.com/api/docs/guides/batch) charge half for them. Switchyard has no
batches: send those requests to the provider directly.

**8. Set `max_tokens`.** It doesn't make a normal answer cheaper, but it limits a runaway one, and the cap
sets less aside. Thinking counts toward it. If it is too low, you pay for an answer that was cut off. The
status page marks those.
