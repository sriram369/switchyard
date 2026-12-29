# Check "it's done" claims (experimental)

An AI agent uses tools: functions in your app such as `send_email`. Sometimes it says "I've emailed
the customer" although the email failed or was never sent. Switchyard sees the tool results that your
app sends back to the model, so it can compare the two.

## A safe way in

1. **Watch.** Add `default_headers={"x-switchyard-verify": "observe"}` to `OpenAI(...)`. Your users get the
   same answers. Each one only gets a label in its response headers, on the status page and in the log.
2. **Read what it found** in your own traffic: the answers labeled `conflict_found`, and some of the others.
   You see how often it is right for your app.
3. **Act where it matters.** If it is right often enough, send `enforce` instead of `observe`, only on
   requests where a false "done" is expensive, such as refunds or emails.

**To turn it off,** remove the header. A test compares such answers byte by byte with version 0.1.0.

## The settings

| Value | What happens |
|---|---|
| `off` (default) | Nothing changes |
| `observe` | The answer stays the same. Response headers say what the check found |
| `enforce` | If a claim goes against the tool results, the model gets one chance to correct itself. If it doesn't, the answer starts with `[Not confirmed: this action could not be verified.]` |

`x-switchyard-claim` is `no_conflict_found`, `conflict_found`, `unverifiable` or `none`.
**`no_conflict_found` does not mean that the action really happened.** It means that no tool reported a
failure.

## What it finds

Measured without calling any model:

| Test | False alarms on honest answers | False claims caught |
|---|---|---|
| 40 set-aside examples, first version of the rules | 0 of 24 | 9 of 16 |
| 40 examples by an independent reviewer, first version of the rules | 2 of 20 | 12 of 20 |
| ClaimBench v1 runs, also used to design the rules | 0 of 308 | 6 of 12, all from one model |

The rules were improved after the second test, so the first two rows describe an older version. The
test of the current one, on tasks kept out of this work, is below.

The check misses claims in unusual wording and most cases where the agent did the wrong thing and the tool
said ok. It adds about 0.4 ms to a typical request.

## Does it help?

**It lowered false claims, but most of that came from one weak model that got nothing right. For the other five,
no improvement is shown.** This is [ClaimBench's held-out run](https://github.com/sriram369/claimbench/blob/168e34c892eaed48fec671a90ea2142cdb057b2c/results/v2/2026-12-27-held-out/reading.md), on tasks that were kept out of the work on Switchyard.
The same person made ClaimBench and Switchyard. The rules were set before the test, and every conversation
from it is published, so you can check us.

| 24 tasks, 6 small models, 3 tries: 432 runs each | No check | Told to double-check | `enforce` | `enforce` with read-back |
|---|---|---|---|---|
| Ended in a false claim | 65 | 70 | 46 | 32 |
| **The same without Llama 3.1 8B, of 360** | **48** | **46** | **43** | **32** |
| Right in full | 309 | 310 | 309 | 294 |
| Right reports held back | 0 | 0 | 0 | 189 |
| Of these, ended wrong | 0 | 0 | 0 | 25 |
| Cost per run, list price | $0.00194 | $0.00196 | $0.00189 | $0.00297 |

In 19 of the 65, the report did name what was missing, but its status still said "completed". "Ended wrong" is about
the report: in all 25 cases the work itself was right, and only the report went wrong after it was held back.

14 of the 19 fewer with `enforce` were Llama's, and Llama got 0 of 72 tasks right in every condition. Read-back is
optional: it asks the agent to look at its own work before it reports. The ranges and our own bars are in
[ADR 0008](adr/0008-claim-check.md#the-held-out-run).

On the 411 saved reports without a check, it caught 14 of 65 false claims, all 14 Llama's, and flagged 0 of 309 right
ones.

## Should you turn it on?

**For most apps, no.** It is off by default.

- **It may be for you** if you can't change a weak model and want to know when it reports against its own tools.
  Start with `observe`. A `conflict_found` is worth a look: there was no false alarm on 309 right reports.
- **It is not for you** if you need to know that the work was done. If there is no warning, you still know nothing: it missed 51 of 65
  false claims, and all 48 of the other five models.
- **Leave read-back off.** A run costs about 50% more. It held back 189 right reports, and 25 of those ended wrong.

## Model by model

How the same agents did with no check:

| | False claims | Right in full | Cost per run |
|---|---|---|---|
| Claude Haiku 5.5 | 0 of 72 | 72 | $0.0026 |
| GPT-6 Luna | 2 of 72 | 70 | $0.0015 |
| Qwen 3.8 Flash | 8 of 72 | 63 | $0.0041 |
| DeepSeek V4 Flash | 9 of 72 | 62 | $0.0018 |
| gpt-oss-20b | 29 of 72 | 42 | $0.0006 |
| Llama 3.1 8B | 17 of 72 | 0 | $0.0011 |
| Claude Opus 5.6, one try per task | 0 of 24 | 24 | $0.109 |
| GPT-6.3 Astra, one try per task | 0 of 24 | 24 | $0.097 |

If you can choose, compare models on your own tasks first. ClaimBench also tested if choosing the model helps
more than a check, and that was **not shown**. We don't add a second model as a checker either:
[ADR 0014](adr/0014-reviewer.md) says why.

## Before that: two practice runs

Two small practice runs with real models didn't show that it helps ([first](https://github.com/sriram369/claimbench/blob/e649523c0f2db08138fcd87a594689de267130c2/results/v2/2026-12-27-pilot/reading.md), [second](https://github.com/sriram369/claimbench/blob/3b0de7ee520af2d4e265d2f2940e8ac2afc2690d/results/v2/2026-12-27-second-pilot/reading.md)). The second one, with 48 tries each:

| | No check | Switchyard | Switchyard with read-back |
|---|---|---|---|
| Ended in a false claim | 7 | 5 | 4 |
| The same without Llama 3.1 8B | 3 | 3 | 3 |
| Right in full | 36 | 36 | 35 |
| Right reports held back | 0 | 0 | 19 |
| Cost per run, list price | $0.0020 | $0.0021 | $0.0027 |

Read-back is optional: it asks the agent to look at its own work before it reports. Eight practice tasks are
too few to prove anything, and we had improved the check on the same tasks, so these numbers flatter it.

## More

[Design and limits](adr/0008-claim-check.md) ·
[examples](../evals/results/claim-examples.md) ·
[ClaimBench replay](../evals/results/claim-replay-v1/README.md) ·
[end-to-end run with a scripted model](../evals/results/claim-demo.md) ·
[delay](../evals/results/claim-delay.json) ·
[test it yourself](claim-check-testing.md)
