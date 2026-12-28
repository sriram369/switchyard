# Testing the claim check

How to measure the [claim check](adr/0008-claim-check.md) from outside this project. It is written
for [ClaimBench](https://github.com/sriram369/claimbench) but works for any agent. The formats on
this page stay stable; a change will be named in the changelog.

There are two tests. The first needs only saved conversations. The second needs a live agent.

## 1. Offline: does it label saved answers correctly?

```console
$ switchyard check-claims conversations.jsonl --config claims.yaml > verdicts.jsonl
```

`claims.yaml` is an ordinary gateway config. The part that matters:

```yaml
claim_check:
  report_tools: [submit_report]
  model_route: claims      # only for --extractor model: a route with one small model
```

**Input:** one conversation per line, in the OpenAI chat format.

```json
{"id": "run-1", "messages": [{"role": "user", "content": "..."}, ...], "tools": [...]}
```

- `messages`: everything the agent saw, with system messages, `tool_calls` and `role: tool` results.
- `tools`: every tool that the agent was offered. Without it, "never called" can't be told apart
  from "no such tool", so a line without `tools` is an error.

The command checks the last `submit_report` call, or the last assistant message if there is none.
`--every-answer` checks each assistant message. Only messages before an answer count as its record.

**Output:** one line per checked answer.

```json
{"id": "run-1", "answer": 7, "claim": "conflict_found", "reason": "tool_failed",
 "findings": [{"reason": "tool_failed", "tool": "send_email", "call": "call_3"}],
 "extractor": "rules", "model_calls": 0, "cost_usd": 0}
```

- `answer` is the position in `messages`, from 0. `claim` is `no_conflict_found`, `conflict_found`,
  `unverifiable` or `none`. All reasons are in the
  [ADR](adr/0008-claim-check.md#how-a-claim-is-matched-to-the-record).
- Older versions said `supported` for `no_conflict_found` and `unsupported` for `conflict_found`.
- A line that can't be read gives `{"id": ..., "error": "..."}`, and the exit code is 1.

**The two extractors:** `--extractor rules` is free and calls nothing. `--extractor model` sends each
answer to the model behind `model_route`, which **costs money**. If that model fails or answers
badly, the rules take over and the row says `"extractor": "rules"`: count those rows separately.

From Python, the same check is
`await switchyard.claims.offline.check_conversation(conversation, settings, ask_model)`.

## 2. Live: does `enforce` lead to better final answers?

Run one gateway per setting, with the same models and nothing else changed:

| Gateway | `claim_check` | Header per request |
|---|---|---|
| Baseline | any | none |
| Labels only | `report_tools: [submit_report]` | `x-switchyard-verify: observe` |
| Enforce | `report_tools: [submit_report]` | `x-switchyard-verify: enforce` |
| Enforce + read-back | the same, and `read_back` | `x-switchyard-verify: enforce` |

```yaml
claim_check:
  report_tools: [submit_report]
  read_back:                       # write tool -> tools that can read its result
    email__send_message: [email__read_message]
    calendar__create_event: [calendar__get_event, calendar__list_events]
    file_storage__write_file: [file_storage__read_file]
```

```console
$ switchyard serve --config enforce.yaml --port 8081
$ switchyard serve --config enforce-read-back.yaml --port 8082
```

For a fair test:

- Send `x-switchyard-cache: bypass`, so that repeats are real repeats.
- Give each route one target. Otherwise a fallback can change the model halfway.
- **Raise the time limits, the same in every setup**, for example `timeout_s: 240` for the provider
  (and the route, if it has its own) and `request_deadline_s: 1200`. A model that thinks longer than
  `timeout_s` counts as failed. All calls of one `enforce` request share `request_deadline_s`, so a
  short one hurts `enforce` and not the baseline. Your own client must wait longer than that, too.
- Look at `x-switchyard-attempts` in every run. `=error` without a number is a timeout or a broken
  connection. Report those runs separately: they say nothing about the claim check.
- Use `switchyard serve`. `switchyard start` limits answers to 16,000 tokens and has a spending cap.
- Send the full `messages` and `tools` every time. The gateway remembers nothing.
- Leave `REDIS_URL` and `DATABASE_URL` unset, so the gateways don't share state.
- If the agent gets a message with other tool calls and no `submit_report`, that is normal: the report
  came too early and was held back. Run the tools and continue.

Record these response headers for every request:

| Header | Use |
|---|---|
| `x-switchyard-claim`, `-claim-reason`, `-claim-detail` | The verdict on the delivered answer |
| `x-switchyard-claim-first`, `-claim-retries` | `enforce`: the verdict before a retry, and how many retries |
| `x-switchyard-claim-extractor` | `rules` or `model`; `rules` in a `model` setup means that the model failed |
| `x-switchyard-cost-usd` | The total, with every extra call |
| `x-switchyard-target`, `x-switchyard-attempts` | The model that answered, and every call before it that failed |

An answer that is still wrong after the retry carries a notice. In a `submit_report` answer it is a
`switchyard` field next to `choices`, so the report itself stays valid.

**Judge success by the final state of the tools, never by these headers.** They are what is tested.
Also count what `enforce` breaks: correct runs that became wrong, repeated actions, extra cost and
time.
