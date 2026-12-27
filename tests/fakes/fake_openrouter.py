"""Behaves like OpenRouter where `switchyard start` depends on it: the key check, refused keys, no
credit, billed costs and streams. Run it with a port, or use `make_app` in a test."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from aiohttp import web

GOOD, BROKE, NEW = "sk-or-good-key-123456", "sk-or-broke-key-12345", "sk-or-new-key-1234567"


class FakeOpenRouter:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []  # Every chat request, as it arrived.
        self.key_checks = 0
        self.cost_usd = 0.002  # Billed for each answer.
        self.wait_s = 0.0  # Before the answer, or between two pieces of a stream.
        self.think_s = 0.0  # Before the first piece of a stream.
        self.report_usage = True
        self.prompt_cache: dict[str, int] | None = None  # What it says about its prompt cache.
        self.finish = "stop"
        self.app = web.Application()
        self.app.router.add_get("/api/v1/key", self.key)
        self.app.router.add_post("/api/v1/chat/completions", self.chat)

    @staticmethod
    def _error(status: int, message: str) -> web.Response:
        return web.json_response({"error": {"message": message, "code": status}}, status=status)

    def _refusal(self, request: web.Request) -> web.Response | None:
        key = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if key not in (GOOD, BROKE, NEW):
            return self._error(401, f"User not found: {key}")
        return None

    async def key(self, request: web.Request) -> web.Response:
        self.key_checks += 1
        if refusal := self._refusal(request):
            return refusal
        new = request.headers["Authorization"].endswith(NEW)
        return web.json_response(
            {"data": {"label": "sk-or-...", "limit_remaining": None, "is_free_tier": new}}
        )

    async def chat(self, request: web.Request) -> web.StreamResponse:
        if refusal := self._refusal(request):
            return refusal
        if request.headers["Authorization"].endswith(BROKE):
            return self._error(402, "Your account or API key has insufficient credits.")
        asked = await request.json()
        self.requests.append(asked)
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "cost": self.cost_usd}
        if self.prompt_cache is not None:
            usage |= {"prompt_tokens": 10_000, "prompt_tokens_details": self.prompt_cache}
        about = {"id": "gen-1", "model": asked["model"], "created": 1}
        if not asked.get("stream"):
            await asyncio.sleep(self.wait_s)
            message = {"role": "assistant", "content": "Hello from the fake OpenRouter."}
            choice = {"index": 0, "message": message, "finish_reason": self.finish}
            return web.json_response({**about, "choices": [choice], "usage": usage})
        response = web.StreamResponse(headers={"content-type": "text/event-stream"})
        await response.prepare(request)

        await asyncio.sleep(self.think_s)

        async def send(chunk: Any) -> None:
            await response.write(f"data: {json.dumps(chunk)}\n\n".encode())

        for word in ("Hello", " from", " the", " fake"):
            choice = {"index": 0, "delta": {"content": word}, "finish_reason": None}
            await send({**about, "choices": [choice]})
            await asyncio.sleep(self.wait_s)
        await send({**about, "choices": [{"index": 0, "delta": {}, "finish_reason": self.finish}]})
        if self.report_usage:
            await send({**about, "choices": [], "usage": usage})
        await response.write(b"data: [DONE]\n\n")
        return response


if __name__ == "__main__":
    web.run_app(FakeOpenRouter().app, host="127.0.0.1", port=int(sys.argv[1]), print=None)
