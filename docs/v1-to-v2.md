# From v1 to v2

"v1" and "v2" are names for the two stages of this project. The release numbers are:

| Stage | Release | State |
|---|---|---|
| v1 | [0.1.0](https://github.com/sriram369/switchyard/tree/v0.1.0), released 2026-12-10 | finished, kept as it was |
| v2 | planned as 2.0.0 | in progress, not released |

There is no 1.x release. The next one is numbered 2.0.0 so that the number matches the story, and
because removing the demo settings can break an old config file.

| v1, first screen | v2, first screen |
|---|---|
| ![The v1 website: the headline "Keep answering when a model doesn't.", a paragraph of technical terms and a block of shell commands](images/v1/first-screen.png) | ![The v2 website: a railway track leads from an app to Switchyard. The main model is frozen, so the switch leads to the backup model](images/v2/first-screen.png) |

[The full v1 page](images/v1/home-full.png), captured 2026-12-27 before it was replaced. Some panels
show an unfinished background; that is the screenshot tool, not the page.

## What v1 was

A working gateway: a small server between an app and the AI models it uses. It tried a backup model
when one failed, reused answers to exact repeats, recorded the cost of each request, and was
[benchmarked](../bench/results/) against a real running server.

## What was wrong with it

1. **It was hard to understand.** The page opened with shell commands and terms such as `base_url`
   and "circuit breakers". It never showed the problem it solved.
2. **Visitors spent the author's money.** The website had a live demo that called real models on the
   author's own key.
3. **It did what other gateways already do.** Backup models are in
   [LiteLLM](https://docs.litellm.ai/docs/proxy/reliability),
   [Portkey](https://portkey.ai/docs/product/ai-gateway/fallbacks) and
   [OpenRouter](https://openrouter.ai/docs/guides/routing/model-fallbacks), and LiteLLM and Portkey
   also save answers (checked 2026-12-27).
4. **Its router barely helped.** The `auto` rule picks a cheap or an expensive model for each
   question. On 58 scored prompts it was as good as the expensive model on 56. Always using the cheap
   model scored 55, at about a third of the cost. ([`router.json`](../evals/results/router.json))
5. **It had no streaming.** Streaming sends an answer piece by piece as it is written. v1 refuses
   such requests with a clear error.

6. **Setup was work.** A new user wrote a config and set two environment variables before the first
   real answer, and nothing limited what a mistake could cost.

## What v2 has changed so far

| Problem | v2 today | Evidence |
|---|---|---|
| Hard to understand | The site opens with a switch that you can operate: freeze the main model and watch the backup answer. The README tells the same story in the same order | the pictures above |
| Visitors spent the author's key | The demo is gone. The site replays recorded requests, and users run Switchyard with their own key | [ADR 0007](adr/0007-no-hosted-demo.md) |
| The router barely helped | We tested it against four other simple rules. None clearly beat always using the cheap model, so `auto` is off and the result is published | [ADR 0013](adr/0013-no-auto-router.md) |
| Same features as other gateways | Hardly. The [claim check](claim-check.md) is new. In a test on tasks kept out of this work, false claims fell from 65 to 46 in 432 runs each, but 14 of those 19 fewer came from one weak model that got no task right. Without it, they went from 48 to 43 in 360, and no improvement is shown | [ADR 0008](adr/0008-claim-check.md) |
| Setup took a config file and two environment variables | `switchyard start` asks for the key, keeps it in the keychain and stops at $1.00 a day. Tested from an installed package with a simulated OpenRouter, not yet with the real one | [ADR 0010](adr/0010-local-start.md), [tests](../tests/e2e/test_start_process.py) |
| No streaming | Answers can arrive piece by piece, and a backup model can take over until the first piece. Tested with simulated models, not yet with real ones | [ADR 0009](adr/0009-streaming.md), [tests](../tests/test_streaming.py) |

This page gets a new line only when something works and has been measured.

## Where the hosted demo went

The demo let anyone type a question on the website and get a real answer. It could also pretend that
the main model was down, to show the backup taking over. It had limits per visitor and per day, but
every answer was still paid for with the author's key, so v2 replaced it with recordings.

The code is kept in the v0.1.0 release:

- [`src/switchyard/demo.py`](https://github.com/sriram369/switchyard/blob/v0.1.0/src/switchyard/demo.py): the endpoint's limits
- [`site/components/live-demo.tsx`](https://github.com/sriram369/switchyard/blob/v0.1.0/site/components/live-demo.tsx): the panel on the website
- [`deploy/vercel.yaml`](https://github.com/sriram369/switchyard/blob/v0.1.0/deploy/vercel.yaml): the hosted server's settings
- [`tests/test_demo.py`](https://github.com/sriram369/switchyard/blob/v0.1.0/tests/test_demo.py): its tests

From a clone: `git show v0.1.0:src/switchyard/demo.py`.

## The v1 results stay

[`bench/results/`](../bench/results/) and [`evals/results/`](../evals/results/) hold the v1
measurements from 2026-12-10, unchanged. Results for v2 will be saved next to them in new files, so
the two can be compared. The benchmark and router numbers in the README and on the site are v1 numbers.
