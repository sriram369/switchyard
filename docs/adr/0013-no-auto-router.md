# 0013. Don't recommend the `auto` route

Date: 2026-12-27. Status: accepted. Changes [0004](0004-rule-based-auto-router.md).

## Context

`model: "auto"` guesses how hard a request is and picks the cheap or the expensive model. v1 shipped it
and said that it was weak. It paid for the expensive model 4 times, and 1 of those was needed. The plan
was to train a better rule on the saved labels.

So we asked first: **do the labels contain a simple rule that beats always using the cheap model?**

## How we tested

`make eval-router` answered 60 prompts with Claude Haiku 5.5 and Claude Sonnet 5.5, and GPT-4.1 compared
the answers without knowing which was which. 58 pairs could be scored. The judge preferred the expensive
answer for 3 of them. Those 3 "need" the expensive model.

[`evals/router_options.py`](../../evals/router_options.py) tries the simple options on these saved
labels, for free. Two rules keep the test fair:

- **Held back.** The rule for each prompt is learned from the other 57. A rule that has seen the answer
  proves nothing.
- **Compared with chance.** Random picks also find some of the 3. "Chance" is how often as many random
  picks would find at least as many.

## What we found

| Option, held back | Sent to the expensive model | Found of the 3 | As good as the expensive model | Cost | Chance |
|---|---|---|---|---|---|
| **Always the cheap model** | 0 | 0 | 55 of 58 | $0.011 | |
| The `auto` rule as shipped | 4 | 1 | 56 of 58 | $0.034 | 20% |
| Its score, with a learned limit | 3 | 0 | 55 of 58 | $0.028 | |
| Length of the prompt, with a learned limit | 4 | 1 | 56 of 58 | $0.036 | 20% |
| Kind of task, labeled by hand | 20 | 0 | 55 of 58 | $0.080 | |
| Same as the most similar known prompt | 3 | 0 | 55 of 58 | $0.035 | |
| Always the expensive model | 58 | 3 | 58 of 58 | $0.242 | |

- **Nothing clearly beats always using the cheap model.** `auto` was better on 1 prompt, for 3 times the
  cost. Random picks do that in 1 of 5 tries.
- **Testing a rule on its own prompts would have fooled us.** Kind of task and the most similar prompt
  both found 3 of 3 that way, and 0 of 3 when held back.
- **The labels are weak too.** The judge preferred the cheap answer for 6 prompts and the expensive one
  for 3. In 2 of the 3, it called both answers correct. The 1 that `auto` found is one of these 2.

Source: [`router-options.json`](../../evals/results/router-options.json). A test checks that it follows
from the labels.

## What this can't show

- 3 hard prompts are far too few to learn from. The true share that needs the expensive model could be
  anything from 1% to 14% (exact 95% interval for 3 of 58).
- It does not show that no rule can work. It shows that we have no evidence for one.
- The prompts are short, one-turn questions of at most 212 characters. Agents with tools and long
  conversations were not tested.
- The models were Haiku 5.5 and Sonnet 5.5. The starter config now uses Sonnet 5.6.

## Decision

1. **`auto` is off in every config we ship,** and the README, the site and the start text no longer
   suggest it. Pick a route by name: `fast` for most requests, `smart` or `best` where you have seen the
   cheap model fail.
2. **The code stays,** so the experiment can be repeated. A config with an `auto` section works as
   before. To try it: `auto: {simple: fast, complex: smart, threshold: 0.5}`.
3. **No learned router.** It would have learned from 3 examples.

## Options we rejected

- **Delete the rule.** Then nobody could check this result, and v1 configs would stop working.
- **Pay for more labels of the same kind.** To see 50 hard prompts, we would need about 970 prompts at
  the same rate, which is about $6 at $0.0064 for each prompt in the first run. That is cheap, but it
  would only describe short questions that the cheap model already answers well.
- **Ask a small model to rate each request.** It adds a delay and a cost to every request, and without
  better labels we could not tell if it works.

## What could work instead

Guessing before the answer is hard. Checking after it may be easier: ask the cheap model first, and pay
for the expensive one only if a check fails ([related research](https://arxiv.org/abs/2605.06350)). The
[claim check](0008-claim-check.md) is such a check for agents. Whether that saves money has to be
measured with real models, so there is no claim about it yet. [ADR 0014](0014-reviewer.md) proposes a better
check, and what has to be true before anyone builds on it.
