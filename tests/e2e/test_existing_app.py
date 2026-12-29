"""The before and after that the README and the site show: an app that uses OpenAI's own library,
pointed at Switchyard by changing two lines. Both versions run for real."""

from __future__ import annotations

import difflib
import os
import subprocess
import sys
from collections.abc import Iterator

import pytest
import yaml
from test_gateway_process import ROOT, free_port, spawn, stop, wait

pytestmark = pytest.mark.e2e

APP = ROOT / "examples" / "existing_app"
BEFORE, AFTER = (APP / "before.py").read_text(), (APP / "after.py").read_text()
ADDRESS = "http://127.0.0.1:8080"
OBSERVE = 'default_headers={"x-switchyard-verify": "observe"}'
README = (ROOT / "README.md").read_text()
CLAIM_CHECK = (ROOT / "docs/claim-check.md").read_text()


@pytest.fixture(scope="module")
def ports(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[int, int]]:
    """A model server, and Switchyard in front of it."""
    model, gateway = free_port(), free_port()
    target = {"provider": "up", "model": "m", "input_per_mtok": 1, "output_per_mtok": 2}
    config = {
        "auth": {"required": False},
        "providers": {"up": {"kind": "openai", "base_url": f"http://127.0.0.1:{model}/v1"}},
        "routes": {"fast": {"targets": [target]}},
    }
    path = tmp_path_factory.mktemp("app") / "gateway.yaml"
    path.write_text(yaml.safe_dump(config))
    env = {k: v for k, v in os.environ.items() if k not in ("REDIS_URL", "DATABASE_URL")}
    serve = ["-m", "switchyard.cli", "serve", "--config", str(path), "--port", str(gateway)]
    processes = [spawn(["-m", "bench.mock_upstream", "--port", str(model)]), spawn(serve, env)]
    try:
        wait(f"http://127.0.0.1:{model}/admin/stats")
        wait(f"http://127.0.0.1:{gateway}/healthz")
        yield model, gateway
    finally:
        for process in processes:
            stop(process)


def run(source: str, **env: str) -> str:
    done = subprocess.run(
        [sys.executable, "-c", source],
        env={"PATH": os.environ["PATH"], **env},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_the_app_works_before_and_after(ports: tuple[int, int]) -> None:
    model, gateway = ports
    direct = run(BEFORE, OPENAI_BASE_URL=f"http://127.0.0.1:{model}/v1", OPENAI_API_KEY="sk-x")
    through = run(AFTER.replace(ADDRESS, f"http://127.0.0.1:{gateway}"))
    assert direct
    assert through == direct


def test_one_more_argument_turns_the_check_on(ports: tuple[int, int]) -> None:
    source = AFTER.replace(ADDRESS, f"http://127.0.0.1:{ports[1]}")
    source = source.replace('api_key="not-needed"', f'api_key="not-needed", {OBSERVE}')
    source = source.replace("completions.create(", "completions.with_raw_response.create(", 1)
    source = source.replace("answer.choices[0].message.content", "str(dict(answer.headers))")
    assert "'x-switchyard-claim'" in run(source)
    assert OBSERVE in CLAIM_CHECK


def test_only_two_lines_change_and_the_readme_shows_them() -> None:
    changed = [
        line
        for line in difflib.unified_diff(BEFORE.splitlines(), AFTER.splitlines(), n=0)
        if line[:1] in "+-" and line[:3] not in ("+++", "---")
    ]
    assert [line[0] for line in changed] == ["-", "+", "-", "+"]
    for line in changed:
        assert f"\n{line}\n" in README
