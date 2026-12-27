"""End to end: the real `switchyard serve` process, a real upstream process, real HTTP.

Covers what in-process tests can't: CLI startup, config loading from disk, the ASGI server,
request-id propagation, and failover when an upstream process actually dies.
"""

from __future__ import annotations

import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.e2e


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait(url: str) -> None:
    for _ in range(200):
        try:
            httpx.get(url, timeout=0.5)
            return
        except httpx.HTTPError:
            time.sleep(0.05)
    raise RuntimeError(f"{url} never came up")


def spawn(args: list[str], env: dict[str, str] | None = None) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, *args], cwd=ROOT, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip


def stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        proc.wait(10)


class Stack:
    def __init__(self, tmp: Path) -> None:
        self.primary_port, self.secondary_port, self.port = free_port(), free_port(), free_port()
        self.key = "sk-e2e-" + secrets.token_hex(16)
        self.url = f"http://127.0.0.1:{self.port}"
        self.auth = {"Authorization": f"Bearer {self.key}"}

        def upstream(port: int) -> dict[str, object]:
            return {"kind": "openai", "base_url": f"http://127.0.0.1:{port}/v1", "timeout_s": 1}

        def target(provider: str, model: str) -> dict[str, object]:
            return {"provider": provider, "model": model, "input_per_mtok": 1, "output_per_mtok": 2}

        config = {
            "auth": {"required": True},
            "providers": {
                "primary": upstream(self.primary_port),
                "secondary": upstream(self.secondary_port),
            },
            "routes": {"fast": {"targets": [target("primary", "a"), target("secondary", "b")]}},
            "resilience": {
                "attempts_per_target": 1,
                "breaker_failure_threshold": 2,
                "breaker_reset_s": 60,
            },
        }
        self.config_path = tmp / "gateway.yaml"
        self.config_path.write_text(yaml.safe_dump(config))
        self.procs: dict[str, subprocess.Popen[bytes]] = {}

    def start(self) -> None:
        for name, port in (("primary", self.primary_port), ("secondary", self.secondary_port)):
            self.procs[name] = spawn(
                ["-m", "bench.mock_upstream", "--port", str(port), "--latency-ms", "5"]
            )
            wait(f"http://127.0.0.1:{port}/admin/stats")
        env = {k: v for k, v in os.environ.items() if k not in ("REDIS_URL", "DATABASE_URL")}
        env["SWITCHYARD_API_KEYS"] = f"e2e:{self.key}"
        self.procs["gateway"] = spawn(
            ["-m", "switchyard.cli", "serve", "--config", str(self.config_path),
             "--port", str(self.port)],
            env,
        )  # fmt: skip
        wait(f"{self.url}/healthz")

    def chat(self, text: str = "hello", **headers: str) -> httpx.Response:
        body = {"model": "fast", "messages": [{"role": "user", "content": text}]}
        return httpx.post(
            f"{self.url}/v1/chat/completions",
            json=body,
            headers={**self.auth, **headers},
            timeout=10,
        )

    def stream(self) -> tuple[httpx.Headers, list[str]]:
        body = {"model": "fast", "messages": [{"role": "user", "content": "hi"}], "stream": True}
        url = f"{self.url}/v1/chat/completions"
        with httpx.stream("POST", url, json=body, headers=self.auth, timeout=10) as response:
            assert response.status_code == 200
            events = [line.removeprefix("data: ") for line in response.iter_lines() if line]
        return response.headers, events


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[Stack]:
    s = Stack(tmp_path)
    try:
        s.start()
        yield s
    finally:
        for proc in s.procs.values():
            stop(proc)


def test_serves_requests_end_to_end(stack: Stack) -> None:
    health = httpx.get(f"{stack.url}/healthz").json()
    assert health["state"] == "cache+breakers=memory, ledger=memory"
    r = stack.chat(**{"x-request-id": "e2e-1"})
    assert r.status_code == 200
    assert r.headers["x-switchyard-target"] == "primary/a"
    assert r.headers["x-request-id"] == "e2e-1"
    assert r.json()["choices"][0]["message"]["role"] == "assistant"


def test_rejects_requests_without_a_key(stack: Stack) -> None:
    r = httpx.post(f"{stack.url}/v1/chat/completions", json={"model": "fast", "messages": []})
    assert r.status_code == 401


def test_fails_over_when_the_primary_process_dies(stack: Stack) -> None:
    assert stack.chat().headers["x-switchyard-target"] == "primary/a"
    stack.procs["primary"].kill()
    stack.procs["primary"].wait()
    first = stack.chat("after kill 1")
    assert first.status_code == 200
    assert first.headers["x-switchyard-target"] == "secondary/b"
    assert "primary/a=error" in first.headers["x-switchyard-attempts"]
    stack.chat("after kill 2")  # Second failure: threshold reached, circuit opens.
    third = stack.chat("after kill 3")
    assert third.headers["x-switchyard-attempts"].startswith("primary/a=circuit_open")


def test_a_stream_fails_over_when_the_primary_process_dies(stack: Stack) -> None:
    headers, events = stack.stream()
    assert (headers["x-switchyard-target"], events[-1]) == ("primary/a", "[DONE]")
    stack.procs["primary"].kill()
    stack.procs["primary"].wait()
    headers, events = stack.stream()
    assert (headers["x-switchyard-target"], events[-1]) == ("secondary/b", "[DONE]")
    assert "".join(events).count('"ok "') == 20
    usage = httpx.get(f"{stack.url}/v1/usage", headers=stack.auth).json()
    assert usage["data"]["default"]["requests"] == 2


def test_a_stream_that_breaks_in_the_middle_ends_with_an_error(stack: Stack) -> None:
    mode = {"mode": "break"}
    httpx.post(f"http://127.0.0.1:{stack.primary_port}/admin/mode", json=mode)
    headers, events = stack.stream()
    assert headers["x-switchyard-target"] == "primary/a"
    assert "".join(events).count('"ok "') == 3
    assert "stream_interrupted" in events[-1]


def test_usage_is_attributed_to_the_key_holder(stack: Stack) -> None:
    stack.chat(**{"x-switchyard-feature": "e2e-feature"})
    usage = httpx.get(f"{stack.url}/v1/usage?group_by=user", headers=stack.auth).json()
    assert usage["data"]["e2e"]["requests"] == 1
