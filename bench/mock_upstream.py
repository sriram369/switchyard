"""A fake OpenAI-compatible upstream with controllable latency and failure modes.

    python -m bench.mock_upstream --port 9001 --latency-ms 50

POST /admin/mode {"mode": "healthy" | "error" | "hang"} switches behavior at runtime:
  error: every request gets a 503 immediately (an overloaded provider)
  hang:  requests are accepted and never answered (a blackholed provider, the worst case)
Killing the process gives the third outage shape: connection refused.
"""

from __future__ import annotations

import argparse
import asyncio
import random
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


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
    async def chat(request: Request) -> JSONResponse:
        body = await request.json()
        if state["mode"] == "error":
            return JSONResponse({"error": {"message": "overloaded"}}, status_code=503)
        if state["mode"] == "hang":
            await asyncio.sleep(3600)
        delay = max(0.0, latency_ms + rng.uniform(-jitter_ms, jitter_ms)) / 1000
        await asyncio.sleep(delay)
        state["served"] += 1
        words = sum(len(str(m.get("content", "")).split()) for m in body.get("messages", []))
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
