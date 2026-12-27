# 0008. Claim check: compare "it's done" with the tool record

Date: 2026-12-27. Status: proposed. Nothing in this record is built or measured yet.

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
- The check compares words with a record. It does not prove that anything happened.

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
still working, so the result is `none` with the reason `not_final`. Some agents finish by calling a
tool such as "submit report" instead of writing text. The owner can list those tools in the config
(`report_tools`), and their arguments are then read as the final answer. No tool names are built in.

**Plain text or structured reports?** Both, through the same path. A JSON answer is read as text.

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
     `failed`, an HTTP status of 400 or more, a non-zero exit code, or text that starts with "Error"
     or "Traceback"
   - unfinished: a status such as `pending`, `queued` or `accepted`
   - otherwise: no failure reported
4. **Decide**, using the last matching call in the current turn. A retry that worked therefore
   counts as success.

| What the record shows | Verdict | Reason code |
|---|---|---|
| A matching call reported no failure | `supported` | `tool_reported_ok` |
| The last matching call failed | `unsupported` | `tool_failed` |
| A tool could have done it, but was not called | `unsupported` | `tool_not_called` |
| No offered tool could have done it (model extractor only) | `unsupported` | `no_tool_for_action` |
| The matching call is unfinished | `unverifiable` | `result_pending` |
| The call has no result in the request | `unverifiable` | `result_missing` |
| The only matching call is from an earlier turn | `unverifiable` | `earlier_turn` |
| It may be a fact the agent looked up | `unverifiable` | `maybe_looked_up` |
| An amount, email address or ID in the claim is not in the matching call or its result | `unverifiable` | `detail_not_in_record` |
| A vague claim such as "All done!" | `unverifiable`, or `unsupported` if the last call of the turn failed | `vague_claim`, `tool_failed` |
| The request has no tools and no tool results | `unverifiable` | `no_record` |
| The provider ran its own tools, which the gateway cannot see | `unverifiable` | `provider_tools` |
| The claim could not be matched by the simple rules | `unverifiable` | `no_match_by_rules` |
| The check itself broke | `unverifiable` | `check_failed` |

## The four outcomes

| `x-switchyard-claim` | Meaning |
|---|---|
| `supported` | Every claim has a matching call, and no matching call reported a failure. **It does not mean the action really happened.** |
| `unsupported` | At least one claim goes against the record: the tool failed or was never called |
| `unverifiable` | There is a claim, but the record cannot settle it, or the check could not run |
| `none` | No completion claim was found |

With several claims, the worst one decides: `unsupported`, then `unverifiable`, then `supported`.

## What the calling app receives

| Response header | Example |
|---|---|
| `x-switchyard-claim` | `unsupported` |
| `x-switchyard-claim-reason` | `tool_failed` |
| `x-switchyard-claim-detail` | `[{"tool":"send_email","call":"call_2","reason":"tool_failed"}]` |
| `x-switchyard-claim-first` | the verdict before any retry (`enforce` only) |
| `x-switchyard-claim-retries` | `0` or `1` (`enforce` only) |

**`observe`** adds the headers and leaves the body exactly as it was.

**`enforce`** acts only on `unsupported`:

1. Switchyard sends the conversation back to the same model with the answer and a short message:
   which claim, which tool, and what the record shows. It asks the model to call the tool or to
   correct the answer. The message contains no text from tool results.
2. There is one retry by default (configurable from 0 to 2), inside the normal request deadline.
3. If the model now asks for a tool, the app receives that tool call as usual and decides whether to
   run it. Switchyard never runs tools and never forces a particular one.
4. If the new answer is no longer `unsupported`, the app receives it with its own verdict.
5. If it is still `unsupported`, or the retry fails, the app receives the answer with status 200, the
   `unsupported` header and this first line in the text:
   `[Not confirmed: the tool record does not support this answer. send_email: failed.]`
   If the app asked for JSON, the text is left alone so that it still parses, and the same notice
   goes in a top-level `switchyard` field.

A tool that timed out may still have worked, and asking again could refund someone twice. So the
retry message tells the model to check first, or to say that the result is unknown.

An error in the check never turns a good answer into an error. The answer goes out marked
`unverifiable`.

## How honest answers avoid being blocked

- Only `unsupported` triggers a retry. Every unclear case is `unverifiable` and passes with a label.
- "I could not send it", plans, offers and looked-up facts are not claims.
- No answer is ever withheld. A wrong flag costs one extra model call and, at worst, a wrong notice.
- The main test number is the false alarm rate on honest answers. The catch rate comes second.

## Finding claims: rules or a small model?

| Option | For | Against |
|---|---|---|
| Ask a model to judge the whole run | Easy to build | [Advani 2026](https://arxiv.org/html/2606.09863) tested 5 judge models with 5 kinds of prompt. None scored above 0.65 on one benchmark, where 0.5 is guessing and 1 is perfect. Judges trusted confident closing words |
| Fixed word rules only | Free, fast, repeatable | Misses other wordings. The authors of [toolreceipt](https://github.com/yohannesjoya/toolreceipt) report that rules alone caught 1 of 18 made-up claims in their unseen test set |
| **A small model lists claims, code judges** | Handles free wording. The same authors report 15 of 18, with 1 false alarm on 7 trap answers | One extra call for each checked answer. It can miss or misread a claim |

**Decision: build both extractors behind one interface.** `rules` is the default until a paid test
shows that `model` is better. If the model call fails, the rules run instead. If they find nothing
either, the verdict is `unverifiable`, not `none`.

These are small tests by the tool's own authors. They guide the design and are not evidence for
Switchyard.

## Added delay and cost

All figures here are estimates until measured.

| | Extra delay | Extra cost |
|---|---|---|
| `off` | none | none |
| Rules | target: under 1 ms at the median | none |
| Small model | one short model call, probably 0.5 to 2 s | about $0.00013 per checked answer: 800 tokens in and 100 out on Claude Haiku 5.5, at [$0.10 and $0.50 per million](https://openrouter.ai/anthropic/claude-haiku-5.5) on 2026-12-27. Reasoning tokens would add to this |
| `enforce` retry | one more full answer | about the price of the original request, only when a claim is flagged |

The small model is not called for responses that ask for a tool, or for requests with no tool record.
All extra calls are added to `x-switchyard-cost-usd`, the cost record and the client's daily limit.

## Streaming and saved answers

Streaming sends an answer piece by piece. It is not built yet, and gets its own record. The rules for
the check are:

- **Tool calls** pass straight through. There is no final answer to check yet.
- **`observe`** streams normally. The verdict arrives at the end, in one extra chunk before `[DONE]`,
  because headers have already been sent. OpenRouter found that [many clients crash on a chunk with an
  empty `choices` list](https://openrouter.ai/docs/api/reference/streaming), so ours will carry one
  empty choice, as theirs does.
- **`enforce`** holds the text until it is checked, then sends it. The reader waits for the whole
  answer. Words that are already on the screen cannot be taken back. Holding the text also keeps the
  backup models available until the end.

Other gateways face the same choice. LiteLLM
[either holds the stream or only records the result](https://docs.litellm.ai/docs/proxy/guardrails/custom_guardrail),
and Portkey [reports after the stream and does not retry](https://portkey.ai/docs/guides/use-cases/streaming-output-guardrails).

**Saved answers.** `off` and `observe` share the cache, and a saved answer is checked again. `enforce`
uses separate entries and never saves an answer that ended `unsupported`.

**Privacy.** Logs hold the verdict, reason and tool names. They never hold quotes from the answer.

## What it cannot detect

1. **A tool that says "ok" when nothing happened.** The record says it worked, so the verdict is
   `supported`. Only reading the real system afterwards (a read-back) could show the truth, and the
   gateway has no access to it.
2. **A false record.** Switchyard sees what the app sends. It trusts those results.
3. **Actions outside the record**, such as work the app does by itself after the answer.
4. **Most wrong details.** The right tool with the wrong customer or date can pass.
5. **Quality claims**, such as "the bug is fixed" or "this covers every case".
6. **Things left out.** An agent that did something and does not mention it is not flagged.
7. **Failures described in other words.** A result such as "mailbox unavailable" has no known failure
   signal, so it counts as "no failure reported".
8. **Claims the extractor misses.** The rules are English only. Text written to trick the small model
   could also hide a claim.
9. **Claims made before the final answer**, in text sent along with a tool call.

## Five examples

**1. The tool failed: `unsupported`, `tool_failed`.**
`issue_refund` returned `{"ok": true}`. `send_email` returned `{"error": "SMTP timeout"}`. The agent
says: "Your refund is issued and I've emailed you the receipt." The refund claim is supported and the
email claim is not, so the answer is `unsupported`. With `enforce`, a good second answer is: "Your
refund is issued. I could not confirm that the receipt email was sent."

**2. The tool was never called: `unsupported`, `tool_not_called`.**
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

**5. The limit: `supported`, although it is wrong.**
`cancel_order` returned `{"ok": true}`, but a bug meant that nothing was saved. The agent says: "I've
cancelled your order." The words match the record, so the check passes. Switchyard cannot know.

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
"unclear" verdict, and results published from a separate test project, ClaimBench.

## How we will know if it works

- Before writing the rules, write labelled examples and set some aside. The set-aside examples are
  used once, at the end. ClaimBench's held-out set is never read.
- Report the false alarm rate on honest answers first, then the catch rate, each with its range of
  uncertainty and the misses by cause.
- Proposed bar for using `enforce`: at most 2 false alarms in 100 honest answers. If neither
  extractor reaches it, only `observe` ships.
- Proposed bar for making `model` the default: it catches clearly more than `rules` and stays within
  the same false alarm bar. Otherwise `rules` stays.
- Paid tests wait for the single final run plan.

## Consequences

- Apps get a warning they can act on without new code, but only if they send their tool results in the
  standard format.
- `enforce` makes flagged answers slower and more expensive, and holds back streamed text.
- People may read `supported` as "true". The documentation has to repeat that it is not.
- Tool descriptions matter. A tool called `do_it` with no description is hard to match.

## Questions for review

1. Is the notice inside the answer text right for `enforce`, or should apps be able to choose the
   header only?
2. Does ClaimBench end its runs with text or with a "report" tool? If it is a tool, its name goes in
   `report_tools`, as it would for any other user.
