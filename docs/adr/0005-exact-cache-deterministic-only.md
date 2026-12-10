# 0005. Exact-match cache for deterministic requests only

Date: 2026-12-09. Status: accepted.

## Context

Repeated prompts (classification, extraction, eval suites) are paid for every time. A semantic
cache would hit more often but can return an answer to a different question.

## Decision

Key on SHA-256 of the canonical JSON of the route plus every request field except `user`,
`stream`, `stream_options`, `metadata` and `model`. Cache only `temperature: 0, n: 1` requests by
default, because a stored answer to a sampled request silently changes what the caller asked for.
`x-switchyard-cache: force | bypass` overrides per request. A hit is recorded in the ledger with
the cost it would have had, so savings are measured, not claimed.

## Consequences

- Measured on 5,000 requests with prompts drawn Zipf(s=1) from 2,000 templates: 77.1% hit rate,
  77.1% of upstream spend saved, hit p50 0.46 ms vs miss p50 51 ms (bench/results/cache.json).
- No request coalescing: 1,144 upstream calls for 1,082 distinct prompts, because concurrent
  identical misses both go upstream. A singleflight lock in Redis would remove those 62 calls.
- The hit rate depends entirely on the workload; the benchmark states its workload next to the
  number.
