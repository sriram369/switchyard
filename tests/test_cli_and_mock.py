"""The CLI's config check and the in-process mock provider."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import chat

from switchyard.cli import main
from switchyard.config import load_config
from switchyard.providers import (
    Disposition,
    MockProvider,
    OpenAICompatProvider,
    ProviderError,
    build_providers,
)


def test_check_prints_each_route_chain(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with_auto = tmp_path / "auto.yaml"
    with_auto.write_text(
        Path("examples/mock.yaml").read_text() + "auto: {simple: fast, complex: smart}\n"
    )
    assert main(["check", "--config", str(with_auto)]) == 0
    out = capsys.readouterr().out
    assert "fast: flaky/tiny -> steady/tiny-backup" in out
    assert "auto: fast | smart at 0.5" in out


@pytest.mark.parametrize(
    "path", ["switchyard.yaml", "examples/mock.yaml", "deploy/vercel-shared.yaml"]
)
def test_auto_is_off_until_it_works(path: str) -> None:
    assert load_config(path).auto is None  # ADR 0013


def test_check_reports_invalid_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("providers: {}\nroutes: {}\n")
    assert main(["check", "--config", str(bad)]) == 2
    assert "invalid config" in capsys.readouterr().err


def test_check_reports_missing_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", "--config", "nope.yaml"]) == 2


def test_build_providers_makes_one_instance_per_provider() -> None:
    providers = build_providers(load_config("switchyard.yaml"))
    assert isinstance(providers["openrouter"], OpenAICompatProvider)
    providers = build_providers(load_config("examples/mock.yaml"))
    assert isinstance(providers["flaky"], MockProvider)


async def test_mock_provider_answers_with_usage() -> None:
    provider = MockProvider("m")
    result = await provider.chat(chat(text="one two three"), model="tiny", timeout_s=1)
    assert result.body["model"] == "tiny"
    assert result.usage.prompt_tokens == 3
    assert "one two three" in result.body["choices"][0]["message"]["content"]
    assert provider.calls == ["tiny"]


async def test_mock_provider_injects_failures() -> None:
    provider = MockProvider("m", failure_rate=1.0, failure_status=429)
    with pytest.raises(ProviderError) as err:
        await provider.chat(chat(), model="tiny", timeout_s=1)
    assert err.value.disposition is Disposition.RETRY


async def test_mock_provider_counts_multipart_content() -> None:
    provider = MockProvider("m", latency_ms=1)
    payload = {
        "messages": [{"role": "user", "content": [{"type": "text", "text": "a b"}, {"type": "x"}]}]
    }
    result = await provider.chat(payload, model="tiny", timeout_s=1)
    assert result.usage.prompt_tokens == 2


@pytest.mark.parametrize("mock", [False, True])
def test_init_writes_a_valid_config(tmp_path: Path, mock: bool) -> None:
    target = tmp_path / "switchyard.yaml"
    args = ["init", "--config", str(target)] + (["--mock"] if mock else [])
    assert main(args) == 0
    config = load_config(target)
    assert set(config.routes) == {"fast", "smart"} | (set() if mock else {"best"})
    assert config.auth.required is not mock


def test_init_refuses_to_overwrite(tmp_path: Path) -> None:
    target = tmp_path / "switchyard.yaml"
    target.write_text("mine")
    assert main(["init", "--config", str(target)]) == 1
    assert target.read_text() == "mine"
    assert main(["init", "--config", str(target), "--force", "--mock"]) == 0


def test_shipped_template_matches_the_repo_config() -> None:
    repo = load_config("switchyard.yaml")
    template_path = Path("src/switchyard/templates/openrouter.yaml")
    assert load_config(template_path) == repo


def test_serve_mock_uses_the_bundled_config_without_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uvicorn

    started: dict[str, object] = {}
    monkeypatch.chdir(tmp_path)  # No switchyard.yaml here.
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: started.update(kw))
    assert main(["serve", "--mock", "--port", "9999"]) == 0
    config = load_config(os.environ["SWITCHYARD_CONFIG"])
    assert config.auth.required is False
    assert set(config.routes) == {"fast", "smart"}
    assert started["port"] == 9999
    # A fresh private directory per run, never a fixed shared path.
    path = Path(os.environ["SWITCHYARD_CONFIG"])
    assert path.parent.name.startswith("switchyard-")
    assert oct(path.parent.stat().st_mode & 0o777) == "0o700"
    assert main(["serve", "--mock", "--port", "9999"]) == 0
    assert Path(os.environ["SWITCHYARD_CONFIG"]).parent != path.parent
