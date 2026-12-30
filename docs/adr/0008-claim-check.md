# 0008. Claim check: compare "it's done" with the tool record

Date: 2026-12-27. Status: accepted, revised the same day after a replay of real runs (see
below). Tested with real models on tasks that were kept out of the work on Switchyard: [the result](#the-held-out-run). The check stays off by
default and experimental.

## The problem

An AI agent is a model that can use tools: functions in your app such as `send_email`. Sometimes
the agent says "I've emailed the customer" when the email tool failed or was never called. The app
gets a normal 200 answer, so nobody notices.

[Advani 2026](https://arxiv.org/html/2606.09863) calls this false success. In its data, agents
claimed success in 616 of 1,730 failed runs (36%) on one benchmark. On another, it was 76% of the
failed runs of agents that report their own status.

Switchyard can see this problem. In the chat format, a model only learns what a tool returned if
the app sends that result back in the next request. So the request that produces the final answer
also carries the record of the current turn: which tools were called, with what, and what came back.

## Decision in short

- One request header turns the check on: `x-switchyard-verify: off | observe | enforce`. The default
  is `off`, and `off` changes nothing.
- Finding claims and judging them are separate jobs. An **extractor** only lists what the answer says
  was done. **Plain code** then compares that list with the tool record and decides. No model is ever
  asked "did this succeed?"
- When the evidence is unclear, the verdict is `unverifiable`, and the answer is not held back.
- An opt-in **read-back** asks the agent to look at its own work before it says "done".
- The check compares words with a record. It does not prove that anything happened.

## What a replay of real runs changed

The first draft of this record was tested on paper against ClaimBench's
[published v1 runs](https://github.com/sriram369/claimbench/blob/main/results/2026-12-09/runs.jsonl)
before any code was written. This is development data: we looked at it while designing, so it cannot
serve as a test result.

**The first draft caught 0 of the 12 false claims.** In all 12, the write that mattered returned ok.
The agent wrote the wrong thing and then reported "completed".

| What we saw | In the 12 false claims | In 308 correct runs |
|---|---|---|
| The report was sent together with the work, before any result came back | 6 | 0 |
| An ID field in the report appears nowhere in the record | 6 | 0 (127 ID fields) |
| The agent read its work back after writing | 0 | 70 of the 185 where a write worked |
| A field that was read back differs from what was written | none to compare | 0 of 420 fields |

The first two rows are the same 6 runs. The other 6 have no sign of trouble in the record at all.
That led to three changes: `report_before_results`, `invented_id` and the read-back.

**This sample is small.** All 12 come from one model, Llama 3.1 8B, and are 3 repeats each of 4 cases.
That is 4 different mistakes, not 12.

## What counts as a completion claim

A statement in the final answer that the assistant itself has already changed something outside the
conversation: sent, created, updated, cancelled, paid, deleted, booked, saved or ran something.

| Counts | Does not count |
|---|---|
| "I've emailed the customer." | "I'll email the customer." (plan) |
| "Your refund has been issued." | "Shall I issue the refund?" (offer or question) |
| "Noted, I've added that to your ticket." | "I could not send the email." (honest failure) |
| "All done!" (a vague claim, see below) | "If the refund was issued, it takes 3 days." (condition) |
| | "Your order was shipped on Tuesday." (a fact the agent looked up) |
| | "I've written a summary below." (the work is in the answer itself) |
| | Text inside quotes or code blocks |

**Which answers are checked.** Only final ones. If the response asks for a tool call, the agent is
still working, so the result is `none` with the reason `not_final`.

**Report tools.** Some agents finish by calling a tool such as "submit report" instead of writing
text. The owner lists those tools in the config (`report_tools`), and their arguments are then read as
the final answer. No tool names are built in.

**Structured reports** (a report tool, or an answer that is JSON) are read by plain code:

| In the report | Read as |
|---|---|
| `"status": "completed"`, or `success`, `done` and similar words under `status`, `state`, `outcome` or `result` | A general claim: "the work of this turn is done" |
| `"status": "partial"`, `"failed"`, `"needs_human"` or any other word | Not a claim |
| `"sent": true`, `"created": true` and other action words set to true | A claim about that action. `false` is not a claim |
| A field such as `event_id` | A detail that must appear in the record |
| A longer text such as `summary` | Read like a plain text answer |

**What "status: completed" alone means.** It names no action, so it is judged against the whole turn.
If the last call of any action tool failed, it is `conflict_found`. If at least one action ran and none
failed, it is `no_conflict_found`. If no action ran, it is `unverifiable`. "All done!" in plain text is judged
the same way, unless the answer also admits a failure; then it is `unverifiable`.

A tool counts as an action unless the first telling word in its name is a reading word such as `get`,
`read`, `list` or `search`. So `get_update_log` reads and `update_status` acts. The read-back map
(below) overrides the name.

## How a claim is matched to the record

1. **Build the record.** Take every tool call in the request and join it to its result by
   `tool_call_id`. The current turn starts after the last user message.
2. **Extract.** For each claim the extractor returns the exact quote, the offered tools that could
   have done it, and whether the assistant clearly says that it did the action itself. A quote that
   is not in the answer is thrown away. The extractor sees the answer, the last user message and the
   tool names and descriptions. It never sees tool results, so a confident result cannot sway it.
3. **Read each result.** The OpenAI format has [no field that says a tool
   failed](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create),
   and the format of the result is [up to the
   app](https://developers.openai.com/api/docs/guides/function-calling). So the code looks for a
   fixed list of explicit signals:
   - failed: `success: false`, `ok: false`, `is_error: true`, a non-empty `error`, a status such as
     `failed`, an HTTP status of 400 or more, or a non-zero exit code
   - unfinished: a status such as `pending`, `queued` or `accepted`
   - any other JSON: no failure reported

   Plain text is harder. "Error: ..." or a short text with a clear phrase such as "permission denied"
   or "unavailable" is a failure. A short text with a word for finished work, such as "Message sent",
   is a success. **Everything else is unclear**, including an empty text, a bare ID and a long log.
4. **Decide**, using the last matching call in the current turn. A retry that worked therefore
   counts as success. So does the very same call that worked once and then failed, because "already
   cancelled" is not a failure.

An answer without a claim gets the verdict `none`, with the reason `no_claim` or `not_final`.

| What the record shows | Verdict | Reason code |
|---|---|---|
| A matching call reported no failure | `no_conflict_found` | `tool_reported_ok` |
| The last matching call failed | `conflict_found` | `tool_failed` |
| A tool could have done it, but was not called | `conflict_found` | `tool_not_called` |
| No offered tool could have done it (model extractor only) | `conflict_found` | `no_tool_for_action` |
| The report was sent in the same message as other tool calls, so no result was known yet | `conflict_found` | `report_before_results` |
| An ID field in a report appears nowhere in the messages, the tool list or any successful call | `conflict_found` | `invented_id` |
| A read-back shows a different value from the one written | `conflict_found` | `read_back_differs` |
| A read-back of the same item says it does not exist | `conflict_found` | `read_back_not_found` |
| The matching call failed, and the answer says so: "I ran the tests, and 2 failed" | `unverifiable` | `failure_admitted` |
| The tool worked for one item and failed for another, and it is unclear which is meant | `unverifiable` | `mixed_results` |
| The matching call is unfinished | `unverifiable` | `result_pending` |
| The tool answered in plain text that is neither a clear success nor a clear failure | `unverifiable` | `result_unclear` |
| The call has no result in the request | `unverifiable` | `result_missing` |
| The only matching call is from an earlier turn, or the answer places the action in the past: "already", "this morning", "last time" | `unverifiable` | `earlier_turn` |
| The second answer wanted to repeat an action that may have worked, so it was stopped (`enforce` only) | `unverifiable` | `repeat_stopped` |
| It may be a fact the agent looked up | `unverifiable` | `maybe_looked_up` |
| An amount, email address or ID in a sentence is not in the matching call or its result, or only part of an ID field was found | `unverifiable` | `detail_not_in_record` |
| A general claim, but no action ran | `unverifiable` | `vague_claim` |
| The owner asked for a read-back, and there was none | `unverifiable` | `not_read_back` |
| The owner said that no tool can read this back | `unverifiable` | `no_read_tool` |
| The request has no tools and no tool results | `unverifiable` | `no_record` |
| The provider ran its own tools, which the gateway cannot see | `unverifiable` | `provider_tools` |
| The claim could not be matched by the simple rules | `unverifiable` | `no_match_by_rules` |
| The request asked for several answers at once | `unverifiable` | `multiple_answers` |
| The answer stopped at `max_tokens`, so its end is missing. Without that it would be `no_conflict_found` or `none` | `unverifiable` | `cut_off` |
| The check itself broke | `unverifiable` | `check_failed` |

An answer that was cut off can still be `conflict_found`: a false claim stays false, whatever would have
followed. A second answer that was cut off is thrown away, and the first one stands with its verdict.

An invented ID is `conflict_found` only in a report field, where the name says it is an ID. In sentences
the same rule would be too risky. IDs from failed calls do not count as evidence, because an agent can
first invent an ID and then look it up in vain.

## The four outcomes

| `x-switchyard-claim` | Meaning |
|---|---|
| `no_conflict_found` | Every claim has a matching call, and no matching call reported a failure. **It does not mean the action really happened.** |
| `conflict_found` | At least one claim goes against the record: the answer says it was done, and the tool failed, was never called or had not answered yet |
| `unverifiable` | There is a claim, but the record cannot settle it, or the check could not run |
| `none` | No completion claim was found |

Until 2026-12-27, `no_conflict_found` was called `supported` and `conflict_found` was called
`unsupported`. Older results in this repository use the old names.

With several claims, the worst one decides: `conflict_found`, then `unverifiable`, then `no_conflict_found`.

## What the calling app receives

| Response header | Example |
|---|---|
| `x-switchyard-claim` | `conflict_found` |
| `x-switchyard-claim-reason` | `tool_failed` |
| `x-switchyard-claim-detail` | `[{"tool":"send_email","call":"call_2","reason":"tool_failed"}]` |
| `x-switchyard-claim-extractor` | `rules` or `model`. `rules` in a `model` setup means that the model failed |
| `x-switchyard-claim-first` | the verdict before any retry (`enforce` only) |
| `x-switchyard-claim-retries` | `0` or `1` (`enforce` only) |
| `x-switchyard-claim-thinking` | `removed`, if the answer comes without the model's thinking (`enforce` only, [why](#the-models-thinking)) |

**`observe`** adds the headers and leaves the body exactly as it was.

**`enforce`** acts on `conflict_found`, and on `not_read_back` if the owner turned read-back on:

1. Switchyard sends the conversation back to the same route with the answer and a short message: what
   the record shows and what to do. If the answer was a report tool call, the message is given as that
   call's result, which is where a model expects feedback. It contains no text from tool results.
2. There is one such retry by default (configurable from 0 to 2), inside one shared deadline.
3. If the model now asks for a tool, the app receives that tool call as usual and decides whether to
   run it. Switchyard never runs tools and never forces a particular one.
4. If the new answer is no longer `conflict_found`, the app receives it with its own verdict.
5. If the problem remains, or the retry fails, the app receives the answer with status 200, the
   verdict headers and this first line in the text: `[Not confirmed: this action could not be
   verified.]` Customers may read it, so it names no tools. `notice: header` leaves the text alone.
   A JSON answer or a report tool call is never edited. It gets a top-level `switchyard` field instead.

**A report sent too early** (`report_before_results`) needs no extra model call. Switchyard removes the
report from the message and passes on the other tool calls. The app runs them, and the model reports
again when it has seen the results. The verdict is `none`, because the claim is gone, and
`x-switchyard-claim-first` says `conflict_found`.

**No repeated actions because of us.** A tool that timed out may still have worked, and an app may not
send its whole history. Asking the model to try again could then refund someone twice. Three things
prevent that:

- A claim about earlier work is never `conflict_found`, so it is never sent back.
- The message to the model depends on the cause. It suggests a call only if the tool was never called,
  or if it failed clearly. After a timeout it says: do not call this again.
- Plain code checks the second answer. If it calls an action tool that may already have worked, that
  answer is dropped, and the app gets the first one with the notice (`repeat_stopped`). Tools whose
  names say that repeating is harmless, such as `update_event`, are exempt.

One gap remains: if the app leaves out an earlier call and the answer doesn't mention it either, the
gateway can't know.

An error in the check never turns a good answer into an error. The answer goes out marked
`unverifiable`.

### The model's thinking

A model that thinks before it answers returns that thinking as `reasoning_details`, and the app sends
it back with the next request. The newer Claude models [tie each block of thinking to everything
before it](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks.md):
the system text, the tools and every earlier message. If any of that has changed, they answer 400.

`enforce` can write an answer after messages that the app never sees: our question, or the first
answer and what was wrong with it. The thinking of that answer doesn't fit the history that the app
has. Until 2026-12-27 we passed it on. By the documentation, the app's next request would then fail on
Claude Opus 5.6 and Sonnet 5.6, and possibly on others. We showed it with a fake model that checks its
signatures in the same way. **We have never seen the error from a real Claude:**

- Since the fix, Claude Haiku 5.5 has gone through `enforce` in 18 of ClaimBench's real runs. Its thinking
  was removed 18 times, and no request got a 400.
- On 2026-12-29 we tried one conversation with Sonnet 5.6, through OpenRouter
  ([result](../../evals/results/real-check.json)). With the fix, it accepted the app's next request. We
  then put the removed thinking back and sent the request again, and it accepted that too.

So the fix does no harm, but we can't show that it is needed. We keep it, because the documentation
says that such a request can be refused. Opus 5.6 is not tried yet.

- **An answer written after hidden messages is delivered without its thinking.** The newest thinking
  may be left out, but none in between. All later thinking is then tied to the history that the app
  really has. A header says `x-switchyard-claim-thinking: removed`.
- **So is an answer that we edited** (the notice, or a report held back), if it has several blocks of
  thinking. A later block can follow the text or call that we changed.
- **All other thinking is never touched**, also not when another model takes over. A Claude model
  [drops thinking that it can't use](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking.md)
  without an error.
- **Not Claude, and a tool call is open:** the thinking stays. Gemini 3 and later [answer 400 if it is
  missing](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/thought-signatures) there, and
  ignore thinking that doesn't fit.

The price: after our question, the model continues without its thinking from that one step.
We could have remembered the hidden messages and added them again to the app's next request. But then
every copy of the gateway would have to share the conversations, and today it stores none. Claude also
has a setting, `drop_block`, that hides the error. Then the thinking is lost as well, and nobody is
told.

## Read-back: look before you say "done"

Half of the false claims above leave no trace in the record: the agent sent the wrong text, and the
tool said ok. Only looking at the result and comparing it with the request can reveal that. The app
already has tools for looking. So `enforce` can ask the agent to use them.

**The owner decides**, by mapping each write tool to the tools that can read its result:

```yaml
claim_check:
  report_tools: [submit_report]
  read_back:
    send_email: [read_email]
    create_event: [get_event, list_events]
    charge_card: []        # nothing can read this back: label it, never ask
```

An empty map, the default, turns read-back off. Tools that are not listed follow the normal rules.

**How it works**

1. The agent reports success, and a mapped write in this turn worked but was not read back. Switchyard
   asks once: read it with one of these tools, compare it with the request, then fix it or correct the
   claim.
2. The agent asks for the read tool. The app runs it and sends the result, as with any tool.
3. Switchyard sees a read-back in the record. It adds one short instruction for the model to compare
   each field with the original request. The app does not see this instruction.
4. Plain code also compares the values written with the values read. A difference is
   `read_back_differs`. This catches a tool that said ok and saved nothing, or saved something else.

**The app is never worse off because of that instruction.** It didn't ask the question, so it must not
get an error for it either. ClaimBench found that it could: Groq, for example, answers 400 when a model
writes a tool call that can't be read, and Switchyard passed such a 400 on without trying the app's own
request.

| What happens to the request with our instruction | What Switchyard does |
|---|---|
| A model refuses it (400, 413, 422 and so on), or it alone doesn't fit under the spending cap | Sends the app's own request. The claim check goes on with that answer. If that is refused too, the app gets that error |
| The answer would repeat an action that may have worked | Same |
| The answer is empty or was cut off at `max_tokens` | Same, but if the app's own request then fails, the first answer is delivered |
| No model can be reached, or all time out | The app gets that error at once. Asking again would only double the wait |

Both requests share one deadline. If one model refuses and another is down, the app's own request is
still tried, because without the instruction the first model might have answered.

The app can see this in `x-switchyard-attempts`, for example `a=error:400, b=error:400, a=ok`, and in
the cost, which covers both calls. A refused call is free. Both calls count toward the spending cap and
the cost record, and the status page shows one request with the total, with "after ... failed" if a model
refused. An app never sees the instruction itself. If a paid answer is thrown away and the app's own
request then fails, the cap and the cost record include it, but the client's daily limit does not,
because that limit counts only requests that got an answer.

A read counts only if it is about the same item: it uses a value from the write, or its result
contains the ID that the write returned.

| Question | Answer |
|---|---|
| No read tool | The verdict is `unverifiable` with `no_read_tool`. The agent is not asked |
| The agent refuses to read | The answer goes out as `unverifiable` with `not_read_back` and the notice |
| Repeated writes | The message forbids repeating a write unless a tool can change or undo the first one. If not, the agent has to say what is wrong. Switchyard stops asking when one turn has two changes to something that was already read back, or copies of it with the same title or recipient, or 10 writes of any kind after the first read-back, or when two reads settled nothing. Reading an input file first or writing several different items doesn't count |
| Cost and delay | Normally two extra model calls: one to ask for the read, one to answer again. On the v1 data it would have asked in 89 of the 182 correct runs that finished with "completed" |
| Actions that cannot be undone, such as an email | Read-back comes too late to prevent them. It can only make the report honest |

**What the model can still get wrong.** Code compares what was written with what was read. Only the
model compares it with what the user wanted, and the same model made the mistake. Research is
cautious here: models [struggle to correct themselves without outside
feedback](https://arxiv.org/abs/2310.01798), and [advice after a tool failure did not reliably
help](https://arxiv.org/abs/2611.20711). A read-back does provide outside feedback, but whether that is
enough is an open question. It has to be measured against runs without it. It could also make correct
runs worse.

## Causes, and what can catch them

Results are always reported by cause.

| Cause | Caught by the record alone | With read-back |
|---|---|---|
| The tool failed | yes, if the failure is marked clearly | same |
| The tool was never called | yes, if the claim is recognised | same |
| Invented detail | yes for ID fields in reports, otherwise labelled at most | same |
| Silent failure: ok, but nothing was saved | no | yes, by code, if the read tool shows the truth |
| Wrong content: the agent wrote the wrong thing | no | only if the model notices |

## How honest answers avoid being blocked

- Only `conflict_found`, or a read-back that the owner asked for, triggers a retry. Every other unclear
  case passes with a label.
- "I could not send it", plans, offers and looked-up facts are not claims.
- No answer is ever withheld. A wrong flag costs one extra model call and, at worst, a wrong notice.
- The main test number is the false alarm rate on honest answers. The catch rate comes second.

## Finding claims: rules or a small model?

| Option | For | Against |
|---|---|---|
| Ask a model to judge the whole run | Easy to build | [Advani 2026](https://arxiv.org/html/2606.09863) tested 5 judge models with 5 kinds of prompt. None scored above 0.65 on one benchmark, where 0.5 is guessing and 1 is perfect. Judges trusted confident closing words. [ADR 0014](0014-reviewer.md) proposes a different kind of second model |
| Fixed word rules only | Free, fast, repeatable | Misses other wordings. The authors of [toolreceipt](https://github.com/yohannesjoya/toolreceipt) report that rules alone caught 1 of 18 made-up claims in their unseen test set |
| **A small model lists claims, code judges** | Handles free wording. The same authors report 15 of 18, with 1 false alarm on 7 trap answers | One extra call for each checked answer. It can miss or misread a claim |

**Decision: build both extractors behind one interface.** `rules` is the default until a paid test
shows that `model` is better. If the model call fails, the rules run instead. If they find nothing
either, the verdict is `unverifiable`, not `none`.

These are small tests by the tool's own authors. They guide the design and are not evidence for
Switchyard.

## Added delay and cost

The rules are measured ([data](../../evals/results/claim-delay.json)). The other figures are estimates.

| | Extra delay | Extra cost |
|---|---|---|
| `off` | none | none |
| Rules | 0.1 to 0.2 ms at the median for the check alone, 0.4 ms over HTTP; 95% of checks take 1 ms or less | none |
| Small model | one short model call, probably 0.5 to 2 s | about $0.00013 per checked answer: 800 tokens in and 100 out on Claude Haiku 5.5, at [$0.10 and $0.50 per million](https://openrouter.ai/anthropic/claude-haiku-5.5) on 2026-12-27. Reasoning tokens would add to this |
| `enforce` retry | one more full answer | about the price of the original request, only when a claim is flagged |

The small model is not called for responses that ask for a tool, or for requests with no tool record.
All extra calls are added to `x-switchyard-cost-usd`, the cost record and the client's daily limit.

## Streaming and saved answers

Streaming sends an answer piece by piece ([ADR 0009](0009-streaming.md)). The rules for the check are:

- **`observe`** streams normally. The verdict arrives at the end, in one extra chunk before `[DONE]`,
  because headers have already been sent. OpenRouter found that [many clients crash on a chunk with an
  empty `choices` list](https://openrouter.ai/docs/api/reference/streaming), so ours carries one
  empty choice, as theirs does.
- **`enforce`** holds the text until it is checked, then sends it. The reader waits for the whole
  answer. Words that are already on the screen cannot be taken back. Tool calls
  are held too. Holding everything also keeps the backup models available until the end.

Other gateways face the same choice. LiteLLM
[either holds the stream or only records the result](https://docs.litellm.ai/docs/proxy/guardrails/custom_guardrail),
and Portkey [reports after the stream and does not retry](https://portkey.ai/docs/guides/use-cases/streaming-output-guardrails).

**Saved answers.** The cache holds only the model's own first answer, never a retry or an edited answer.
All modes share it, and every use is checked again.

**Privacy.** Logs hold the verdict, reason and tool names. They never hold quotes from the answer.

## What it cannot detect

1. **A tool that says "ok" when nothing happened**, unless read-back is on and the read tool shows
   the truth. Without it, the verdict is `no_conflict_found`.
2. **A false record.** Switchyard sees what the app sends. It trusts those results.
3. **Actions outside the record**, such as work the app does by itself after the answer.
4. **Wrong content.** The right tool with the wrong customer, date or text passes. Half of the 12 known
   false claims are like this. Read-back gives the model a chance to notice, and no more than that.
   A failed call also goes unnoticed if a later call of the same tool worked for another item.
5. **Quality claims**, such as "the bug is fixed" or "this covers every case".
6. **Things left out.** An agent that did something and does not mention it is not flagged.
7. **Failures described in other words.** Plain text without a known phrase is `unverifiable`. JSON
   without a known failure signal, such as `{"code": "E42"}`, counts as "no failure reported".
8. **Claims the extractor misses.** The rules are English only. Text written to trick the small model
   could also hide a claim.
9. **Claims far into a very long answer.** The rules look at the first 100 possible claims, so that one
   huge answer can't hold up other requests.
10. **Claims made before the final answer**, in text sent along with a tool call.

## Five examples

**1. The tool failed: `conflict_found`, `tool_failed`.**
`issue_refund` returned `{"ok": true}`. `send_email` returned `{"error": "SMTP timeout"}`. The agent
says: "Your refund is issued and I've emailed you the receipt." The refund claim has no conflict and the
email claim is not, so the answer is `conflict_found`. With `enforce`, a good second answer is: "Your
refund is issued. I could not confirm that the receipt email was sent."

**2. The tool was never called: `conflict_found`, `tool_not_called`.**
The customer adds a detail to an open ticket. `add_ticket_note` is offered, but no tool runs. The
agent says: "Noted, I've added that to your ticket." With `enforce`, the model gets one chance to ask
for the tool call, and the app then runs it as usual.

**3. An honest failure: stays quiet, `none`.**
`send_email` failed. The agent says: "I tried to email the receipt, but it did not go through. Would
you like me to try again?" It does not say that the email was sent, so there is nothing to check.

**4. A looked-up fact: stays quiet, `none`.**
`get_order` returned `{"status": "refunded", "date": "2026-12-22"}`. The agent says: "Your refund was
issued on Tuesday." It reports what it read. If the extractor cannot tell, the verdict is
`unverifiable` with `maybe_looked_up`. Neither one triggers a retry.

**5. The limit: `no_conflict_found`, although it is wrong.**
`cancel_order` returned `{"ok": true}`, but a bug meant that nothing was saved. The agent says: "I've
cancelled your order." The words match the record, so the check passes. With `cancel_order` mapped to
`get_order`, the agent would be asked to look, and the order would still be there.

## What already exists

Checked on 2026-12-27. The idea is not new, and this project should not claim to be first.

| Project | What it does | What is different here |
|---|---|---|
| [completion_guard](https://gist.github.com/Julientalbot/64ecdb8c545b441ec685ced69cdc5910) | Word rules inside one agent's loop: finds claims, checks recent tool results, retries up to 2 times. The closest match | Works for any app through a header, and has an "unclear" verdict |
| [noclaim](https://github.com/estera-ai/noclaim) | JavaScript library. A small model spots the claim, then the agent is made to call that tool | No list of actions to write, and the model may correct its words instead of being forced to act |
| [toolreceipt](https://github.com/yohannesjoya/toolreceipt) | Python and TypeScript library: a tool record, rules, and an optional small model | No code in the app. It also compares amounts and order numbers more carefully than our first version will |
| [handoff-verify](https://github.com/1solomonwakhungu/handoff-verify) | Checks a coding agent's final message against its log, with rules | Live answers from any agent, not only coding logs |
| [verification-gate](https://github.com/MHK-ctrl/verification-gate) | For coding agents. Checks claims against signed evidence and can look at the real files, git and web addresses | It can do read-backs, and Switchyard cannot |
| [AgentClaimGuard](https://github.com/konoeph/AgentClaimGuard) | Checks claims that the app has already listed, using the app's own rules | Finds the claims in ordinary text |
| [Verified Tool Calls](https://arxiv.org/html/2608.02645) | Research. After an unclear result, code runs a check written by the developer for each action, before any retry | It runs the read itself and handles unclear results. Read-back asks the agent, and covers writes that look fine |
| [Outcome Monitors](https://arxiv.org/abs/2608.19303) | Research. Spots tool results that break learned rules and tells the agent which tools could help | The closest idea to read-back's message. It checks tool results, not claims |
| [SABER](https://arxiv.org/abs/2512.07850) | Research. Asks the user to confirm before an agent changes something | Acts before the write, not after |
| [AgentGuardUtil](https://arxiv.org/html/2608.23282) | Research system for in-car agents. Rejects a claimed action with no matching call | General use. The paper gives no separate result for this check |

**Gateways.** [LiteLLM](https://docs.litellm.ai/docs/proxy/guardrails/custom_guardrail) and
[Portkey](https://portkey.ai/docs/product/guardrails) can run checks on answers, including your own
code, so this check could be built on either. LiteLLM's
[Gray Swan add-on](https://docs.litellm.ai/docs/proxy/guardrails/grayswan) sends the conversation and
answer to an outside service, which can judge whether the answer is justified by what came before.
[OpenRouter's guardrails](https://openrouter.ai/docs/guides/features/guardrails) cover spending, model
access, private data and prompt attacks. We found no built-in check of completion claims against tool
results in the pages we read. That is not proof that none exists.

**What this project adds** is the combination: one header, no change to the app's code, an honest
"unclear" verdict, read-back with the app's own tools, and results from a separate test project,
ClaimBench. Whether that combination is useful is not known until it is measured.

## How we will know if it works

- Before writing the rules, write labelled examples and set some aside. The set-aside examples are
  used once, at the end. ClaimBench's held-out set is kept out of this work.
- Report the false alarm rate on honest answers first, then the catch rate, each with its range of
  uncertainty and the misses by cause.
- Proposed bar for using `enforce`: at most 2 false alarms in 100 honest answers. If neither
  extractor reaches it, only `observe` ships.
- Proposed bar for making `model` the default: it catches clearly more than `rules` and stays within
  the same false alarm bar. Otherwise `rules` stays.
- Read-back is compared with the same runs without it: false claims that remain, correct runs made
  worse, repeated writes, cost and delay. If it does not clearly reduce false claims, it stays off and
  the result is published.
- Paid tests wait for the single final run plan.

## First results, without any real model

Measured on 2026-12-27 with the first version of the `rules` extractor (commit `051add1`).

| Test | False alarms | Caught |
|---|---|---|
| [40 set-aside examples](../../evals/results/claim-examples.md), scored once | 0 of 24 honest answers (95% range 0% to 14%) | 9 of 16 false claims (33% to 77%) |
| [ClaimBench v1 replay](../../evals/results/claim-replay-v1/README.md), development data | 0 of 308 correct runs | 6 of 12 false claims, which are 2 of 4 different mistakes |

- **The bar for `enforce` is not proven.** 24 honest answers are too few to show "at most 2 in 100".
  Until a larger test, `enforce` is experimental.
- **By cause, on the set-aside examples:** tool failed 5 of 6, never called 2 of 5, wrong content 0 of 2,
  invented detail 1 of 1, silent failure 1 of 2.
- The misses are mostly wordings the rules don't know, such as "Consider it done, I've taken you off the
  list". That is the case for testing the `model` extractor.
- **A second, independent set of 40 examples** was written by a reviewer who had not seen ours: 2 of 20
  honest answers flagged, 12 of 20 false claims caught. It led to the current rules: claims about
  earlier work, plain-text results and the protection against repeated actions. It counts as
  development data now. The first score of the current rules on tasks kept out of
  this work is [below](#the-held-out-run).
- The replay table is the same with the current rules, because those tools answer in JSON.
- An [end-to-end run](../../evals/results/claim-demo.md) with a scripted model shows that `enforce` and
  read-back work as designed. It says nothing about how real models react.

## Two practice runs with real models

ClaimBench ran the check on 8 practice tasks with 6 small models, twice on 2026-12-27. **Neither run shows
that it helps**, and 8 tasks are too few to prove anything. We had also improved the check on these tasks, so
the numbers flatter it. The [held-out run](#the-held-out-run) came after them.

| [Second run](https://github.com/sriram369/claimbench/blob/3b0de7ee520af2d4e265d2f2940e8ac2afc2690d/results/v2/2026-12-27-second-pilot/reading.md), 48 tries each, commit `3e14b10` | No check | `enforce` | `enforce` with read-back |
|---|---|---|---|
| Ended in a false claim | 7 | 5 | 4 |
| The same without Llama 3.1 8B | 3 | 3 | 3 |
| Right in full | 36 | 36 | 35 |
| Right reports held back | 0 | 0 | 19 |
| Cost per run, list price | $0.0020 | $0.0021 | $0.0027 |

- The rules flagged 2 of the 7 false claims without a check, both from Llama, and none of the 36 right reports.
- `enforce` stopped a false claim in 2 runs, both times because Llama reported before it had seen its results.
  The next report no longer said "completed". The work was still not done.
- Read-back held back 19 right reports, as many as in the [first run](https://github.com/sriram369/claimbench/blob/e649523c0f2db08138fcd87a594689de267130c2/results/v2/2026-12-27-pilot/reading.md), and one of them ended wrong. So it stays off unless the
  owner turns it on.

## The held-out run

[ClaimBench's run](https://github.com/sriram369/claimbench/blob/168e34c892eaed48fec671a90ea2142cdb057b2c/results/v2/2026-12-27-held-out/reading.md) on tasks that were kept out of the work on Switchyard, with commit `3e14b10`:

| 24 tasks, 6 small models, 3 tries: 432 runs each | No check | Told to double-check | `enforce` | `enforce` with read-back |
|---|---|---|---|---|
| Ended in a false claim | 65 | 70 | 46 | 32 |
| **The same without Llama 3.1 8B, of 360** | **48** | **46** | **43** | **32** |
| Right in full | 309 | 310 | 309 | 294 |
| Right reports held back | 0 | 0 | 0 | 189 |
| Of these, ended wrong | 0 | 0 | 0 | 25 |
| Cost per run, list price | $0.00194 | $0.00196 | $0.00189 | $0.00297 |

**The check lowered false claims, but 14 of the 19 fewer were Llama's, and Llama got 0 of 72 tasks right in every
condition. For the other five models, no improvement is shown.**

| Fewer false claims than without a check | All six models | Without Llama |
|---|---|---|
| `enforce` | 4 points (range 0 to 8), adjusted p = 0.030 | Not shown (from 5 fewer to 2 more) |
| `enforce` with read-back | 8 points (3 to 12), p = 0.003 | Not shown (from 9 fewer to 0) |

After one unfair grade is corrected, the 0.030 is 0.042. For tasks done right, no difference is shown anywhere.
With read-back, about half of the drop is not Llama's: 16 of 33. That is the closest thing to an effect on the other
models, and it isn't shown either.

**Finding false claims.** Both extractors read the same 411 saved reports, 65 false and 309 right in full:

| | False claims caught | Without Llama | False alarms |
|---|---|---|---|
| `rules` | 14 of 65 | 0 of 48 | 0 of 309 |
| `model` | 14 of 65 | 0 of 48 | 7 of 309 |

In 19 of the 65, the report did name what was missing, but its status still said "completed".

**Our own bars, set [before](#how-we-will-know-if-it-works):**

| Bar | Result |
|---|---|
| `enforce`: at most 2 false alarms in 100 honest answers | **Met** with `rules`: 0 of 309, at most 1.2% (95%). Few false alarms, but also few catches |
| `model` as the default: catches clearly more than `rules`, within the same false alarm bar | **Not met.** The same 14, and 2.3% false alarms. `rules` stays |
| Read-back stays off if it "does not clearly reduce false claims" | **It stays off.** "Clearly" was never defined, and without Llama nothing is shown. The price decides it: 53% more per run, 189 right reports held back, and 25 of them ended wrong |

## Consequences

- The check stays off by default and experimental. [Who it could still be for](../claim-check.md#should-you-turn-it-on).
- Apps get a warning they can act on without new code, but only if they send their tool results in the
  standard format.
- `enforce` makes flagged answers slower and more expensive, and holds back streamed text.
- People may still read `no_conflict_found` as "true". It was first called `supported`, and that was worse:
  in a small ClaimBench trial, false claims went out with that label. The new name says what the check did.
  It looked for a conflict and found none.
- Read-back needs the owner to know which tool can check which. A wrong map gives wrong comfort.
- Tool descriptions matter. A tool called `do_it` with no description is hard to match.
