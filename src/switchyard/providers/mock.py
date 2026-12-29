"""A deterministic in-process provider for tests, load tests and the no-key mode. Spends nothing."""

from __future__ import annotations

import asyncio
import random
import re
import time
from collections.abc import AsyncGenerator
from typing import Any

from switchyard.chunks import as_chunks
from switchyard.providers.base import ChatResult, ProviderError, Usage, classify_status


class MockProvider:
    def __init__(
        self,
        name: str,
        *,
        latency_ms: float = 0.0,
        failure_rate: float = 0.0,
        failure_status: int = 503,
        seed: int = 0,
    ) -> None:
        self.name = name
        self.latency_ms = latency_ms
        self.failure_rate = failure_rate
        self.failure_status = failure_status
        self.calls: list[str] = []  # Models requested, in order. Tests assert on this.
        self._random = random.Random(seed)

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        self.calls.append(model)
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        if self.failure_rate and self._random.random() < self.failure_rate:
            raise ProviderError(
                f"{self.name}: injected HTTP {self.failure_status}",
                status=self.failure_status,
                disposition=classify_status(self.failure_status),
            )
        prompt_tokens = sum(_word_count(m.get("content")) for m in payload.get("messages", []))
        text = f"[{self.name}/{model}] {_last_user_text(payload)[:80]}"
        completion_tokens = _word_count(text)
        body = {
            "id": f"mock-{len(self.calls)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }
        return ChatResult(body=body, usage=Usage(prompt_tokens, completion_tokens))

    async def stream(
        self, payload: dict[str, Any], *, model: str
    ) -> AsyncGenerator[dict[str, Any]]:
        body = (await self.chat(payload, model=model, timeout_s=0)).body
        for chunk in as_chunks(body):
            text = "".join(c["delta"].get("content") or "" for c in chunk["choices"])
            if not text:
                yield chunk
                continue
            for word in re.findall(r"\s*\S+", text):  # Word by word, as real models do.
                delta = {"role": "assistant", "content": word}
                yield {**chunk, "choices": [{**chunk["choices"][0], "delta": delta}]}
                await asyncio.sleep(self.latency_ms / 1000 / 10)

    async def aclose(self) -> None:
        return None


def _word_count(content: Any) -> int:
    if isinstance(content, str):
        return len(content.split())
    if isinstance(content, list):
        return sum(_word_count(part.get("text")) for part in content if isinstance(part, dict))
    return 0


def _last_user_text(payload: dict[str, Any]) -> str:
    for message in reversed(payload.get("messages", [])):
        if message.get("role") == "user" and isinstance(message.get("content"), str):
            return str(message["content"])
    return ""
