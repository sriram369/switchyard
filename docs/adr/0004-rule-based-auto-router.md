# 0004. A rule-based auto router, measured against outcomes

Date: 2026-12-09. Status: accepted, with a known weakness. Since
2026-12-27 `auto` is off and no longer recommended ([0013](0013-no-auto-router.md)).

## Context

`model: "auto"` should send easy requests to a cheap model and hard ones to an expensive model.
Asking a model to decide adds latency and cost to every request, the two things routing exists to
reduce.

## Decision

Score five transparent signals (long prompt 0.4, code 0.3, reasoning words 0.3, tools 0.3, long
conversation 0.2) and route to `complex` at a threshold of 0.5. Return the score and signals in
`x-switchyard-route-reason`.

Evaluate it on outcomes, not on our own labels (`evals/router_eval.py`): answer each of 60 prompts
with both Haiku 5.5 and Sonnet 5.5 through the gateway, have GPT-4.1 compare the answers blind in
random order, and say a prompt "needs smart" only if the judge prefers Sonnet's answer.

## Consequences

Measured (evals/results/router.json, 58 scored prompts, 2 excluded for truncated answers):

| Policy | Quality (as good as Sonnet) | Cost vs always Sonnet |
|---|---|---|
| Always Haiku | 94.8% | 4.5% |
| Auto (this router) | 96.6% | 14.2% |
| Always Sonnet | 100% | 100% |

- Most of the saving comes from defaulting to the cheap model: Haiku 5.5 matched Sonnet 5.5 on
  55 of 58 prompts, and in 2 of the 3 losses the judge called both answers correct. An earlier
  run of the same eval gave 93.1% and 94.8%: the judge varies by a prompt or two between runs.
- The rules do not predict which prompts need Sonnet (precision 25%, recall 33%). We ship them
  because they are cheap and explainable, and say so. The next step is a learned router trained on
  these outcome labels, validated on a held-out set.
- The eval found a real deployment hazard: Claude 5.5 models spend `max_tokens` on reasoning
  first; at 600 tokens 25 of 60 answers were truncated or empty. Requests now set low reasoning
  effort and truncated rows are excluded, never scored.
