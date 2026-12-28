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
current one still needs a new blind test.

The check misses claims in unusual wording and most cases where the agent did the wrong thing and the tool
said ok. It adds about 0.4 ms to a typical request.

## Does it help?

**We don't know yet.** The full test, on tasks that we have not seen, hasn't run. Two small practice runs with
real models didn't show that it helps ([first](https://github.com/sriram369/claimbench/blob/e649523c0f2db08138fcd87a594689de267130c2/results/v2/2026-12-27-pilot/reading.md), [second](https://github.com/sriram369/claimbench/blob/3b0de7ee520af2d4e265d2f2940e8ac2afc2690d/results/v2/2026-12-27-second-pilot/reading.md)). The second one, with 48 tries each:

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
