# 0009. Streaming: another model can take over only before the first piece

Date: 2026-12-27. Status: accepted.

## Context

Streaming sends an answer piece by piece while the model writes it. v1 refused such requests. It is
hard for a gateway because its two main promises need the whole answer: another model takes over
when one fails, and the cost of every request is recorded. In a stream, a model can fail after half
a sentence, and the cost arrives in the last piece or never.

Providers differ in small ways ([OpenRouter](https://openrouter.ai/docs/api/reference/streaming),
[OpenAI](https://developers.openai.com/api/reference/resources/chat), read 2026-12-27):

- An error after the first piece arrives inside the stream, because the HTTP status 200 was already
  sent.
- OpenAI sends token counts only if asked, in an extra chunk with an empty `choices` list. That
  chunk may be missing if the stream is cut. OpenRouter always sends the counts and the cost.
- OpenRouter sends comment lines while it waits. If the client hangs up, some providers stop working
  and stop charging. Others charge for the complete answer.

## Decision

**The first piece decides.** The gateway waits for the first chunk with real content: text, a tool
call, reasoning, or the end of the answer. Comments and chunks with only a role don't count.

| When it fails | What happens |
|---|---|
| Before the first piece: an error, silence, a cut or unreadable stream | Same as without streaming: retry, then the next model ([ADR 0001](0001-classify-upstream-failures.md)). If all fail, the client gets a normal HTTP error |
| After the first piece | The client gets one last chunk with an `error` (code `stream_interrupted`) and no `[DONE]`. The model is **not** switched |
| After the model said it was finished | Nothing. The answer is complete |

Switching after the first piece would glue the words of two models together, and a second model would
not know what the first one had already said.

**Time limits.** The first piece must arrive within the provider's `timeout_s`, and within
`request_deadline_s` over all attempts. After it, no pause may be longer than `timeout_s`. Comments
don't count as progress. A whole stream may take `stream_max_s` (default 600 seconds).

**Circuit breaker.** A stream counts as a success only when it is complete, so a model that starts
well and always breaks off is still skipped in the end. Its success doesn't close a circuit that
opened in the meantime.

**Cost.** The gateway always asks for token counts. If the client didn't ask, the extra chunk is
removed. If the counts never arrive, tokens are **estimated** from the text (4 characters per token)
and marked `estimate`. Counting such requests as free would let a client dodge its daily budget by
hanging up early.

**The client hangs up.** The gateway closes the connection to the provider at once and records what
was used until then. Before the first piece, nothing is recorded.

**Saved answers.** A complete stream is put back together and saved under the same rules and key as
any other answer. A saved answer is sent as a stream if the client asks for one.

**Headers.** `x-switchyard-target` and `-attempts` are known at the first piece, so they are sent. The
cost isn't known yet, so `x-switchyard-cost-usd` is there only for saved and held-back answers. It
is always in the access log and in `/v1/usage`.

**Claim check** ([ADR 0008](0008-claim-check.md)):

- `observe` streams normally and adds one chunk before `[DONE]`, with an empty delta and the verdict
  and cost under `switchyard`. An interrupted answer gets no verdict.
  A saved answer is checked again and carries the same chunk.
- `enforce` asks the model without streaming, checks the answer and sends it as a stream. The reader
  sees nothing until then. This also holds back tool calls, which are no use before they are complete.
  The verdict is in the headers and in the last chunk.

## Options not taken

1. **Continue with another model after a break.** Possible for plain text, by asking it to go on from
   the half answer. It mixes two models without telling anyone and breaks JSON and tool calls. The
   client knows best whether to ask again.
2. **Collect the whole answer, then send it.** Failover would always work, but nothing would stream.
   `enforce` accepts this because an unchecked claim can't be taken back.
3. **Keep reading after the client left, to learn the exact cost.** It pays for text that nobody reads.
4. **Ask OpenRouter for the exact cost afterwards.** One extra call per broken stream, for one provider
   only. Worth adding if estimates turn out to matter.

## Consequences

- A client must handle a stream that ends with an error. The OpenAI libraries raise an exception.
- Estimated costs are rough. If a provider keeps charging after a hang-up, the real cost is higher.
- Prompt tokens of a request that was cancelled before the first piece are not counted.
- A model that thinks silently for longer than `timeout_s` counts as failed, as without streaming.
- A provider that rejects `stream_options` can't be used for streaming. None is known today.
- Some small models or proxies ignore `stream: true` and send a normal answer. It is passed on as a
  stream with one piece.
