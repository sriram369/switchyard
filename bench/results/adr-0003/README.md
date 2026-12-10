# Evidence for ADR 0003: aiohttp, not httpx, for upstream calls

Two 25-second runs of [oha](https://github.com/hatoo/oha) at 128 concurrent connections against
the gateway (`gateway.yaml`, one route to a mock upstream with a fixed 50 ms latency), on the same
Apple M4 laptop, 2026-12-09:

| File | Upstream client | Throughput | p50 | p99 |
|---|---|---|---|---|
| `httpx-c128.oha.json` | httpx (as merged in #1, `29ecf6a`) | 284 req/s | 163 ms | 2,848 ms |
| `aiohttp-c128.oha.json` | aiohttp (from #2, `4c5c86b`, on) | 2,429 req/s | 52 ms | 63 ms |

The same mock upstream served 2,424 req/s directly under the same load.

Reproduce the "after" run:

```shell
python -m bench.mock_upstream --port 9101 --latency-ms 50 &
SWITCHYARD_LOG_LEVEL=WARNING switchyard serve --config bench/results/adr-0003/gateway.yaml --port 8190 &
oha -z 25s -c 128 -m POST -H 'content-type: application/json' \
  -d '{"model":"fast","messages":[{"role":"user","content":"hi"}]}' \
  http://127.0.0.1:8190/v1/chat/completions
```

For the "before" run, check out `29ecf6a` (the last commit on `main` with the httpx provider) and repeat.
