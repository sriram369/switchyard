from __future__ import annotations

import sys
from collections import deque
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest

from switchyard.accounting import MemoryLedger
from switchyard.cache import MemoryCache
from switchyard.chunks import as_chunks
from switchyard.config import GatewayConfig
from switchyard.engine import Engine
from switchyard.providers.base import (
    ChatResult,
    Disposition,
    ProviderError,
    Usage,
    classify_status,
)

sys.path.insert(0, str(Path(__file__).parent / "fakes"))


@pytest.fixture(autouse=True)
def _nothing_of_the_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may open the real keychain, the real spending record or a real key."""
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "fake_keychain.Keyring")
    monkeypatch.setenv("FAKE_KEYCHAIN_FILE", str(tmp_path / "keychain.json"))
    monkeypatch.setenv("SWITCHYARD_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("SWITCHYARD_API_KEYS", raising=False)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ScriptedProvider:
    """Plays back a script per model: an int is an HTTP error status, "timeout" is a timeout,
    a dict is extra usage fields for a success, plus an optional "message" that replaces the
    assistant message. An empty script means success."""

    def __init__(self, name: str, clock: FakeClock | None = None, latency_s: float = 0.0) -> None:
        self.name = name
        self.scripts: dict[str, deque[Any]] = {}
        self.calls: list[tuple[str, dict[str, Any], float]] = []
        self._clock = clock
        self._latency = latency_s

    def script(self, model: str, *steps: Any) -> None:
        self.scripts.setdefault(model, deque()).extend(steps)

    async def chat(self, payload: dict[str, Any], *, model: str, timeout_s: float) -> ChatResult:
        self.calls.append((model, payload, timeout_s))
        if self._clock is not None:
            self._clock.advance(self._latency)
        step = self.scripts.get(model, deque()).popleft() if self.scripts.get(model) else None
        if step == "timeout":
            raise ProviderError(
                f"{self.name}: timeout", status=None, disposition=Disposition.FAILOVER
            )
        if isinstance(step, int):
            raise ProviderError(
                f"{self.name}: HTTP {step}", status=step, disposition=classify_status(step)
            )
        usage: dict[str, Any] = {"prompt_tokens": 1000, "completion_tokens": 500}
        message: dict[str, Any] = {"role": "assistant", "content": "hi"}
        if isinstance(step, dict):
            step = dict(step)
            message = step.pop("message", message)
            usage.update(step)
        body = {
            "id": f"{model}-{len(self.calls)}",
            "object": "chat.completion",
            "model": model,
            "choices": [{"index": 0, "message": message}],
            "usage": usage,
        }
        return ChatResult(
            body=body, usage=Usage(usage["prompt_tokens"], usage["completion_tokens"])
        )

    async def stream(
        self, payload: dict[str, Any], *, model: str
    ) -> AsyncGenerator[dict[str, Any]]:
        for chunk in as_chunks((await self.chat(payload, model=model, timeout_s=0)).body):
            yield chunk

    async def aclose(self) -> None:
        return None


def make_config(**overrides: Any) -> GatewayConfig:
    data: dict[str, Any] = {
        "auth": {"required": False},
        "providers": {"a": {"kind": "mock"}, "b": {"kind": "mock"}},
        "routes": {
            "fast": {
                "targets": [
                    {"provider": "a", "model": "m1", "input_per_mtok": 1.0, "output_per_mtok": 2.0},
                    {"provider": "b", "model": "m2", "input_per_mtok": 3.0, "output_per_mtok": 4.0},
                ]
            },
            "smart": {
                "targets": [
                    {
                        "provider": "b",
                        "model": "big",
                        "input_per_mtok": 10.0,
                        "output_per_mtok": 20.0,
                    }
                ]
            },
        },
        "auto": {"simple": "fast", "complex": "smart", "threshold": 0.5},
        "resilience": {
            "attempts_per_target": 2,
            "backoff_base_s": 0.1,
            "backoff_max_s": 1.0,
            "breaker_failure_threshold": 3,
            "breaker_reset_s": 30,
            "request_deadline_s": 60,
        },
    }
    data.update(overrides)
    return GatewayConfig.model_validate(data)


class Harness:
    def __init__(self, config: GatewayConfig | None = None, latency_s: float = 0.0) -> None:
        self.config = config or make_config()
        self.clock = FakeClock()
        self.sleeps: list[float] = []
        self.a = ScriptedProvider("a", self.clock, latency_s)
        self.b = ScriptedProvider("b", self.clock, latency_s)
        self.cache = MemoryCache(max_entries=100, ttl_s=60, clock=self.clock)
        self.ledger = MemoryLedger()

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)
            self.clock.advance(seconds)

        self.engine = Engine(
            self.config,
            {"a": self.a, "b": self.b},
            cache=self.cache,
            ledger=self.ledger,
            clock=self.clock,
            sleep=sleep,
        )


@pytest.fixture
def harness() -> Harness:
    return Harness()


def chat(model: str = "fast", text: str = "hello", **extra: Any) -> dict[str, Any]:
    return {"model": model, "messages": [{"role": "user", "content": text}], **extra}
