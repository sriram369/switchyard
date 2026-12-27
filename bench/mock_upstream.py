"""A fake OpenAI-compatible upstream with controllable latency and failure modes.

    python -m bench.mock_upstream --port 9001 --latency-ms 50

With `"stream": true` the answer is sent in pieces.

POST /admin/mode {"mode": "healthy" | "error" | "hang" | "break"} switches behavior at runtime:
  error: every request gets a 503 immediately (an overloaded provider)
  hang:  requests are accepted and never answered (a blackholed provider, the worst case)
  break: streams stop after a few pieces (a provider that dies in the middle of an answer)
Killing the process gives the third outage shape: connection refused.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
from collections.abc import AsyncIterator
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse


def build(latency_ms: float, jitter_ms: float, seed: int) -> FastAPI:
    app = FastAPI()
    state: dict[str, Any] = {"mode": "healthy", "served": 0}
    rng = random.Random(seed)

    @app.post("/admin/mode")
    async def set_mode(request: Request) -> dict[str, Any]:
        state["mode"] = (await request.json())["mode"]
        return state

    @app.get("/admin/stats")
    async def stats() -> dict[str, Any]:
        return state

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Response:
        body = await request.json()
        if state["mode"] == "error":
            return JSONResponse({"error": {"message": "overloaded"}}, status_code=503)
        if state["mode"] == "hang":
            await asyncio.sleep(3600)
        delay = max(0.0, latency_ms + rng.uniform(-jitter_ms, jitter_ms)) / 1000
        await asyncio.sleep(delay)
        state["served"] += 1
        words = sum(len(str(m.get("content", "")).split()) for m in body.get("messages", []))
        if body.get("stream"):
            broken = state["mode"] == "break"
            return StreamingResponse(pieces(body, words, broken), media_type="text/event-stream")
        return JSONResponse(
            {
                "id": f"mock-{state['served']}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": body.get("model"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok " * 20},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": words * 4 + 20,
                    "completion_tokens": 120,
                    "total_tokens": words * 4 + 140,
                },
            }
        )

    return app


async def pieces(body: dict[str, Any], words: int, broken: bool) -> AsyncIterator[str]:
    def chunk(delta: dict[str, str], finish: str | None = None) -> str:
        choices = [{"index": 0, "delta": delta, "finish_reason": finish}]
        return event({**about, "choices": choices})

    def event(data: dict[str, Any]) -> str:
        return f"data: {json.dumps(data)}\n\n"

    about = {"id": "mock-stream", "object": "chat.completion.chunk", "created": int(time.time()),
             "model": body.get("model")}  # fmt: skip
    yield chunk({"role": "assistant", "content": ""})
    for number in range(20):
        if broken and number == 3:
            return  # The connection closes without an end or `[DONE]`.
        yield chunk({"content": "ok "})
        await asyncio.sleep(0)
    yield chunk({}, "stop")
    if (body.get("stream_options") or {}).get("include_usage"):
        counts = {"prompt_tokens": words * 4 + 20, "completion_tokens": 120,
                  "total_tokens": words * 4 + 140}  # fmt: skip
        yield event({**about, "choices": [], "usage": counts})
    yield "data: [DONE]\n\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--latency-ms", type=float, default=50)
    parser.add_argument("--jitter-ms", type=float, default=0)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    uvicorn.run(
        build(args.latency_ms, args.jitter_ms, args.seed),
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        backlog=4096,
    )


if __name__ == "__main__":
    main()
