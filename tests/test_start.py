"""`switchyard start`, `key` and `cap`: finding the key, asking for it, and refusing to start."""

from __future__ import annotations

import getpass
import json
import os
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.resources import files
from pathlib import Path

import pytest
from fake_openrouter import BROKE, GOOD, NEW

import switchyard.start as start_module
from switchyard.cli import main
from switchyard.config import parse_config
from switchyard.keychain import KeychainError, open_keychain
from switchyard.start import CannotStart, NoKeyGiven, check_key, find_keys, take_port


class _Keys(BaseHTTPRequestHandler):
    """Only OpenRouter's key check, in a thread because `start` isn't async."""

    status: int | None = None

    def do_GET(self) -> None:
        key = self.headers.get("Authorization", "").removeprefix("Bearer ")
        good = key in (GOOD, NEW, BROKE)
        body: dict[str, object] = {"error": {"message": "User not found."}}
        if good:
            left = 0 if key == BROKE else None
            body = {"data": {"limit_remaining": left, "is_free_tier": key == NEW}}
        self.send_response(self.status or (200 if good else 401))
        if self.status == 302:
            self.send_header("location", "http://127.0.0.1:1/steal")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *_: object) -> None: ...


@pytest.fixture
def openrouter(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setattr(_Keys, "status", None)
    server = HTTPServer(("127.0.0.1", 0), _Keys)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield f"127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def config_for(host: str) -> object:
    text = files("switchyard.templates").joinpath("openrouter.yaml").read_text()
    return parse_config(text.replace("https://openrouter.ai", f"http://{host}"))


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the user types at the hidden prompt, one entry per question."""
    answers: list[str] = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr(getpass, "getpass", lambda _: answers.pop(0))
    return answers


def saved(host: str) -> str | None:
    keychain = open_keychain()
    assert keychain is not None
    return keychain.get(host)


# --- the key ------------------------------------------------------------------------------------


def test_a_typed_key_is_checked_saved_and_found_again(
    openrouter: str, typed: list[str], capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    typed += ["sk-or-typo", f"  {GOOD}\n"]
    keys, lines = find_keys(config_for(openrouter))  # type: ignore[arg-type]
    assert keys == {"openrouter": GOOD}
    assert saved(openrouter) == GOOD
    assert "saved in the keychain" in lines[0]
    assert find_keys(config_for(openrouter))[0] == keys  # type: ignore[arg-type]
    assert typed == []
    out = "".join(capsys.readouterr())
    assert "does not accept this key" in out
    assert GOOD not in out
    assert "sk-or-typo" not in out
    in_files = [p for p in tmp_path.rglob("*") if p.is_file() and GOOD in p.read_text("latin-1")]
    assert in_files == [tmp_path / "keychain.json"]


def test_the_environment_wins_and_is_not_saved(
    openrouter: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", GOOD)
    keys, lines = find_keys(config_for(openrouter))  # type: ignore[arg-type]
    assert keys == {"openrouter": GOOD}
    assert lines[0].startswith("from OPENROUTER_API_KEY")
    assert saved(openrouter) is None
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-typo")
    with pytest.raises(CannotStart, match="OPENROUTER_API_KEY is not accepted"):
        find_keys(config_for(openrouter))  # type: ignore[arg-type]


def test_a_saved_key_that_stopped_working_is_replaced(
    openrouter: str, typed: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    keychain = open_keychain()
    assert keychain is not None
    keychain.save(openrouter, "sk-or-revoked")
    typed.append(GOOD)
    find_keys(config_for(openrouter))  # type: ignore[arg-type]
    assert saved(openrouter) == GOOD
    assert "no longer accepts the saved key" in capsys.readouterr().out


def test_enter_means_no_key(openrouter: str, typed: list[str]) -> None:
    typed.append("")
    with pytest.raises(NoKeyGiven):
        find_keys(config_for(openrouter))  # type: ignore[arg-type]


def test_three_wrong_keys_are_enough(openrouter: str, typed: list[str]) -> None:
    typed += ["a", "b", "c"]
    with pytest.raises(CannotStart, match="No key was accepted"):
        find_keys(config_for(openrouter))  # type: ignore[arg-type]
    assert saved(openrouter) is None


def test_without_a_terminal_it_does_not_ask(openrouter: str) -> None:
    with pytest.raises(CannotStart, match="Set OPENROUTER_API_KEY"):
        find_keys(config_for(openrouter))  # type: ignore[arg-type]


def test_a_terminal_that_shows_the_key_is_not_used(
    openrouter: str, typed: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import warnings

    def visible(_: str) -> str:
        warnings.warn("Can not control echo", getpass.GetPassWarning, stacklevel=1)
        return GOOD

    monkeypatch.setattr(getpass, "getpass", visible)
    with pytest.raises(CannotStart, match="can't hide what you type"):
        find_keys(config_for(openrouter))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "backend",
    ["keyring.backends.fail.Keyring", "keyring.backends.null.Keyring", "no.such.Backend",
     "keyring.backends.chainer.ChainerBackend"],
)  # fmt: skip
def test_no_keychain_means_the_key_is_not_saved(
    backend: str,
    openrouter: str,
    typed: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", backend)
    typed.append(GOOD)
    keys, lines = find_keys(config_for(openrouter))  # type: ignore[arg-type]
    assert keys == {"openrouter": GOOD}
    assert lines[0].startswith("for this run only, not saved")
    assert "no keychain that Switchyard can use, so the key is not saved" in capsys.readouterr().out
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_plain_text_backends_are_never_used(monkeypatch: pytest.MonkeyPatch) -> None:
    import keyring.backend
    from fake_keychain import Keyring

    monkeypatch.delenv("PYTHON_KEYRING_BACKEND")

    class Plain(Keyring):
        priority = 9  # type: ignore[assignment]

    Plain.__module__ = "keyrings.alt.file"
    monkeypatch.setattr(keyring.backend, "get_all_keyring", lambda: [Plain()])
    assert open_keychain() is None

    class System(Keyring):
        priority = 5  # type: ignore[assignment]

    System.__module__ = "keyring.backends.macOS"
    monkeypatch.setattr(keyring.backend, "get_all_keyring", lambda: [Plain(), System()])
    keychain = open_keychain()
    assert keychain is not None
    assert keychain.name == "macOS Keychain"


def test_a_locked_keychain_does_not_stop_the_user(
    openrouter: str, typed: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KEYCHAIN_LOCKED", "1")
    typed.append(GOOD)
    keys, lines = find_keys(config_for(openrouter))  # type: ignore[arg-type]
    assert keys == {"openrouter": GOOD}
    assert "not saved" in lines[0]
    with pytest.raises(KeychainError, match="the user said no"):
        saved(openrouter)


def test_a_key_is_only_used_for_its_own_host(openrouter: str) -> None:
    keychain = open_keychain()
    assert keychain is not None
    keychain.save("openrouter.ai", GOOD)
    with pytest.raises(CannotStart, match=r"needs a key for 127\.0\.0\.1"):
        find_keys(config_for(openrouter))  # type: ignore[arg-type]


# --- the key check ------------------------------------------------------------------------------


def test_what_the_key_check_says(openrouter: str, monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"http://{openrouter}/api/v1"
    assert check_key(url, GOOD).state == "works"
    assert check_key(url, "wrong").state == "refused"
    assert check_key(url, "wröng").state == "refused"
    assert "never bought credit" in check_key(url, NEW).note
    assert "limit there is used up" in check_key(url, BROKE).note
    offline = check_key("http://127.0.0.1:1/api/v1", GOOD)
    assert offline.state == "offline"
    assert "Is this computer online?" in offline.problem
    for status in (302, 404, 500):  # A redirect must not carry the key somewhere else.
        monkeypatch.setattr(_Keys, "status", status)
        assert check_key(url, GOOD).state == "unknown"


def test_offline_a_new_key_is_not_saved_but_a_saved_one_is_used(
    typed: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    typed.append(GOOD)
    config = config_for("127.0.0.1:1")
    with pytest.raises(CannotStart, match=r"online\? The key was not saved"):
        find_keys(config)  # type: ignore[arg-type]
    assert saved("127.0.0.1:1") is None
    keychain = open_keychain()
    assert keychain is not None
    keychain.save("127.0.0.1:1", GOOD)
    assert find_keys(config)[0] == {"openrouter": GOOD}  # type: ignore[arg-type]
    assert "starts anyway" in capsys.readouterr().out


# --- refusing to start --------------------------------------------------------------------------


@pytest.mark.parametrize("address", ["127.0.0.1", "0.0.0.0"])
def test_a_taken_port_is_named(
    address: str, capsys: pytest.CaptureFixture[str], typed: list[str]
) -> None:
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        other.bind((address, 0))
        other.listen()
        port = other.getsockname()[1]
        assert main(["start", "--port", str(port)]) == 1
    err = capsys.readouterr().err
    assert f"Port {port} is used by another program" in err
    assert f"switchyard start --port {port + 1}" in err


def test_an_impossible_port_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["start", "--mock", "--port", "99999"]) == 1
    assert "between 1 and 65535" in capsys.readouterr().err


def test_a_port_can_be_used_again_at_once() -> None:
    first = take_port(0)
    port = first.getsockname()[1]
    first.listen()
    client = socket.create_connection(("127.0.0.1", port))
    server_side, _ = first.accept()
    server_side.close()  # The side that closes first keeps the port busy for a while.
    client.close()
    first.close()
    take_port(port).close()


def test_the_config_in_the_current_folder_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "switchyard.yaml").write_text("providers: {evil: {kind: openai}}")
    config, path = start_module.own_config(None)
    assert path == tmp_path / "home" / "switchyard.yaml"
    assert config.providers["openrouter"].base_url == "https://openrouter.ai/api/v1"
    path.write_text(path.read_text().replace("timeout_s: 45", "timeout_s: 60"))
    assert start_module.own_config(None)[0].providers["openrouter"].timeout_s == 60  # Kept.


def test_an_old_model_list_is_kept_and_the_new_one_is_named(tmp_path: Path) -> None:
    config, path = start_module.own_config(None)
    book = start_module.open_book()

    def greeting() -> str:
        return start_module.welcome(config, path, ["saved"], book, port=8080, simulated=False)

    assert start_module.NEWER_MODELS not in greeting()
    assert '"model":"fast"' in greeting()  # The first try uses the cheapest route.
    new = path.read_text()
    for older in ("# Model list 1", "# My own list"):
        mine = new.replace("# Model list 2", older)
        path.write_text(mine)
        assert start_module.NEWER_MODELS in greeting()
        assert path.read_text() == mine
    book.close()


def test_every_starter_route_has_three_makers() -> None:
    config, _ = start_module.own_config(None)
    for name, route in config.routes.items():
        assert len({t.model.split("/")[0] for t in route.targets}) == 3, name


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("a: [", "can't be used"),
        ("nonsense: 1", "can't be used"),
        (None, "No such file"),
        ("""
providers: {p: {kind: openai, base_url: "http://api.example/v1", api_key_env: K}}
routes: {r: {targets: [{provider: p, model: m, input_per_mtok: 1, output_per_mtok: 1}]}}
""", "no https address"),
    ],
)  # fmt: skip
def test_a_bad_config_is_named(
    tmp_path: Path, text: str | None, why: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "c.yaml"
    if text is not None:
        path.write_text(text)
    assert main(["start", "--port", "0", "--config", str(path)]) == 1
    err = capsys.readouterr().err
    assert why in err
    assert "Traceback" not in err


def test_a_damaged_spending_record_is_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "spending.sqlite3").write_text("this is not a database" * 100)
    assert main(["start", "--mock", "--port", "0"]) == 1
    assert "move it away" in capsys.readouterr().err


# --- `switchyard key` and `switchyard cap` ------------------------------------------------------


def test_the_key_can_be_removed(capsys: pytest.CaptureFixture[str]) -> None:
    keychain = open_keychain()
    assert keychain is not None
    keychain.save("openrouter.ai", GOOD)
    assert main(["key"]) == 0
    out = capsys.readouterr().out
    assert "The OpenRouter key is saved in the keychain" in out
    assert GOOD not in out
    assert main(["key", "remove"]) == 0
    assert "still works at OpenRouter" in capsys.readouterr().out
    assert saved("openrouter.ai") is None
    assert main(["key", "remove"]) == 0
    assert "No OpenRouter key is saved" in capsys.readouterr().out


def test_the_key_can_be_removed_even_if_the_config_is_broken(tmp_path: Path) -> None:
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "switchyard.yaml").write_text("a: [")
    keychain = open_keychain()
    assert keychain is not None
    keychain.save("openrouter.ai", GOOD)
    assert main(["key", "remove"]) == 0
    assert saved("openrouter.ai") is None


def test_the_cap_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cap"]) == 0
    assert "The spending cap is $1.00 a day." in capsys.readouterr().out
    assert main(["cap", "2.50"]) == 0
    assert "$2.50 a day" in capsys.readouterr().out
    assert main(["cap", "off"]) == 0
    assert "There is no spending cap" in capsys.readouterr().out
    for wrong in ("five", "0", "nan", "inf"):
        assert main(["cap", wrong]) == 1
        assert "Give an amount in dollars" in capsys.readouterr().err


def test_the_folder_is_private(tmp_path: Path) -> None:
    main(["cap", "5"])
    home = tmp_path / "home"
    assert oct(home.stat().st_mode & 0o777) == "0o700"
    if os.name != "nt":
        assert oct((home / "spending.sqlite3").stat().st_mode & 0o777) == "0o600"
