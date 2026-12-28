"""`switchyard start`: from nothing to a running gateway in one command (ADR 0010).

Also `switchyard key` and `switchyard cap`, which change what `start` uses.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import getpass
import logging
import math
import os
import re
import socket
import sqlite3
import sys
import urllib.request
import warnings
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from fastapi import FastAPI
from pydantic import ValidationError
from yaml import YAMLError

from switchyard import __version__
from switchyard.config import GatewayConfig, ProviderConfig, load_config, parse_config
from switchyard.keychain import Keychain, KeychainError, open_keychain
from switchyard.router import available_models
from switchyard.spending import CappedPurse, SpendBook, dollars

HOST = "127.0.0.1"
OPENROUTER = "openrouter.ai"
KEYS_PAGE = "https://openrouter.ai/keys"
CREDITS_PAGE = "https://openrouter.ai/settings/credits"


class CannotStart(Exception):
    """The message says what is wrong and what to do."""


class NoKeyGiven(Exception):
    pass


def say(text: str = "") -> None:
    print(text, flush=True)


def home() -> Path:
    """The folder of this user's config and spending record. It never has a key in it."""
    folder = Path(os.environ.get("SWITCHYARD_HOME") or Path.home() / ".switchyard")
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        raise CannotStart(f"Could not create the folder {folder}: {exc.strerror}.") from None
    return folder


def open_book(*, simulated: bool = False) -> SpendBook:
    path = home() / "spending.sqlite3"
    try:
        path.touch(mode=0o600)
        return SpendBook(path, simulated=simulated)
    except (OSError, sqlite3.Error) as exc:
        raise CannotStart(
            f"Could not open the spending record {path}: {exc}. If the file is damaged, move it"
            " away. Today's count then starts at $0."
        ) from None


# --- start --------------------------------------------------------------------------------------


def start(*, mock: bool, port: int, config_path: str | None) -> int:
    # First, so that nobody types a key for a server that can't start.
    listener = take_port(port)
    try:
        port = listener.getsockname()[1]
        keys: dict[str, str] = {}
        path: Path | None = None
        if not mock:
            config, path = own_config(config_path)
            try:
                keys, key_lines = find_keys(config)
            except NoKeyGiven:
                say("No key, so Switchyard starts with simulated models.\n")
                mock = True
        if mock:
            config = parse_config(files("switchyard.templates").joinpath("mock.yaml").read_text())
            path = None
            key_lines = ["none needed, the models are simulated and nothing costs money"]
        book = open_book(simulated=mock)
        app = local_app(config, keys, book, port=port, simulated=mock)
        greeting = welcome(config, path, key_lines, book, port=port, simulated=mock)
        return run(app, listener, greeting)
    finally:
        listener.close()


def take_port(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":  # On Windows this option would let two programs share the port.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        # macOS lets us take 127.0.0.1 from a program that listens on every address.
        if port and _answers(port):
            raise OSError(errno.EADDRINUSE, "in use")
        listener.bind((HOST, port))
    except (OSError, OverflowError) as exc:
        listener.close()
        if isinstance(exc, OverflowError):
            raise CannotStart("The port must be between 1 and 65535.") from None
        if exc.errno == errno.EADDRINUSE:
            if _is_switchyard(port):
                raise CannotStart(
                    f"Switchyard is already running on port {port}: http://{HOST}:{port}"
                ) from None
            raise CannotStart(
                f"Port {port} is used by another program. Choose another one:"
                f" switchyard start --port {port + 1 if port < 65535 else 8081}"
            ) from None
        raise CannotStart(f"Could not use port {port}: {exc.strerror}.") from None
    return listener


def _answers(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex((HOST, port)) == 0


def _is_switchyard(port: int) -> bool:
    # Without a proxy, which could answer for this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{HOST}:{port}/healthz", timeout=2) as response:
            return b'"tracing"' in response.read(2000)
    except (OSError, ValueError):
        return False


def own_config(config_path: str | None) -> tuple[GatewayConfig, Path]:
    """The user's config, written on the first start. A switchyard.yaml in the current folder is
    not used: it may come from someone else, and it decides where the key is sent."""
    path = Path(config_path) if config_path else home() / "switchyard.yaml"
    try:
        if config_path is None and not path.exists():
            template = files("switchyard.templates").joinpath("openrouter.yaml")
            path.write_text(template.read_text())
        config = load_config(path)
    except (OSError, ValueError, YAMLError) as exc:
        detail = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else exc
        raise CannotStart(f"The config file {path} can't be used: {detail}") from None
    for name, provider in config.providers.items():
        url = urlsplit(provider.base_url or "")
        if provider.api_key_env and url.scheme != "https" and url.hostname not in _THIS_COMPUTER:
            raise CannotStart(
                f"Provider {name!r} in {path} has no https address, so the key would be readable"
                " on the way."
            )
    return config, path


def has_newer_models(path: Path) -> bool:
    """Whether this version comes with a newer model list than the one in the user's file. The file
    itself is never changed: the user may have edited it."""
    template = files("switchyard.templates").joinpath("openrouter.yaml").read_text()
    return _list_number(path.read_text()) < _list_number(template)


def _list_number(config: str) -> int:
    found = re.search(r"^# Model list (\d+)", config, re.MULTILINE)
    return int(found[1]) if found else 1  # The first list had no number.


_THIS_COMPUTER = ("127.0.0.1", "localhost", "::1")


def local_app(
    config: GatewayConfig, keys: dict[str, str], book: SpendBook, *, port: int, simulated: bool
) -> FastAPI:
    from switchyard.app import create_app
    from switchyard.engine import Engine
    from switchyard.local import Local
    from switchyard.providers import build_providers
    from switchyard.state import build_state

    needs_keys = bool(os.environ.get(config.auth.keys_env))
    config = config.model_copy(
        update={"auth": config.auth.model_copy(update={"required": needs_keys})}
    )
    # Without the environment: DATABASE_URL may belong to the app that the user is working on.
    state = build_state(config, {})
    engine = Engine(
        config,
        build_providers(config, keys),
        cache=state.cache,
        ledger=state.ledger,
        breakers=state.breakers,
        purse=CappedPurse(book),
    )
    hosts = [host_of(p) for p in config.providers.values() if p.kind == "openai"]
    local = Local(
        port=port,
        book=book,
        simulated=simulated,
        provider=called(hosts[0]) if hosts else "The simulated provider",
        models=available_models(config),
    )
    return create_app(config, engine, local=local)


def run(app: FastAPI, listener: socket.socket, greeting: str) -> int:
    import uvicorn

    class Server(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets)
            # Not earlier: only now does it answer, and only now does Ctrl+C stop it cleanly.
            say(greeting)

    level = os.environ.get("SWITCHYARD_LOG_LEVEL", "WARNING")
    logging.basicConfig(level=level, format="%(message)s")
    server = Server(
        uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=5)
    )
    with contextlib.suppress(KeyboardInterrupt):
        server.run(sockets=[listener])
    say("\nSwitchyard stopped.")
    return 0


NEWER_MODELS = "This version has a newer model list. To see it: switchyard init --config new.yaml"


def welcome(
    config: GatewayConfig,
    path: Path | None,
    key_lines: list[str],
    book: SpendBook,
    *,
    port: int,
    simulated: bool,
) -> str:
    url = f"http://{HOST}:{port}"
    today = book.today()
    cap = "off" if today.cap_usd is None else f"{dollars(today.cap_usd)} a day"
    used = f"{dollars(today.counted_usd)} used today" + (" (simulated)" if simulated else "")
    names = available_models(config)
    first_route = next(iter(config.routes))  # Not sorted: "best" is the dearest.
    question = (
        f"curl -i {url}/v1/chat/completions -H 'content-type: application/json' -d"
        f""" '{{"model":"{first_route}","temperature":0,"messages":[{{"role":"user","""
        """"content":"Say hello"}]}'"""
    )
    rows = [
        ("Status page", url),
        *((("Key" if i == 0 else ""), line) for i, line in enumerate(key_lines)),
        ("Spending cap", f"{cap}, {used}. To change it: switchyard cap 5"),
        *([("Models", str(path))] if path else []),
        *([("", NEWER_MODELS)] if path and has_newer_models(path) else []),
    ]
    model_names = ", ".join(f'"{name}"' for name in names)
    lines = [
        f"Switchyard {__version__} is running. Ctrl+C stops it.",
        "",
        *(f"  {name:<13} {value}" for name, value in rows),
        "",
        "In your app, change the address:",
        "",
        f'  base_url="{url}/v1"',
        "",
        f"and use one of these model names: {model_names}.",
    ]
    if os.environ.get(config.auth.keys_env):
        lines.append(f"Your app needs a key from {config.auth.keys_env}.")
    else:
        lines += ["To try it now, in a second terminal:", "", f"  {question}"]
    return "\n".join([*lines, ""])


# --- the provider's key -------------------------------------------------------------------------


def host_of(provider: ProviderConfig) -> str:
    return urlsplit(provider.base_url or "").netloc.lower()


def called(host: str) -> str:
    return "OpenRouter" if host == OPENROUTER else host


def find_keys(config: GatewayConfig) -> tuple[dict[str, str], list[str]]:
    """A key for each provider that needs one, and a line about each for the user."""
    keychain = open_keychain()
    keys: dict[str, str] = {}
    lines: list[str] = []
    by_host: dict[str, str] = {}
    for name, provider in config.providers.items():
        if provider.kind != "openai" or provider.api_key_env is None:
            continue
        host = host_of(provider)
        if host not in by_host:
            by_host[host], line = _find_key(provider, host, keychain)
            lines.append(line)
        keys[name] = by_host[host]
    return keys, lines or ["none needed"]


def _find_key(provider: ProviderConfig, host: str, keychain: Keychain | None) -> tuple[str, str]:
    assert provider.api_key_env is not None
    assert provider.base_url is not None
    key = os.environ.get(provider.api_key_env, "").strip()
    if key:
        note = _accepted(provider.base_url, host, key, f"The key in {provider.api_key_env}")
        return key, f"from {provider.api_key_env}{note}"

    if keychain is not None:
        try:
            key = keychain.get(host) or ""
        except KeychainError as exc:
            say(f"Switchyard {exc}. You can type the key instead.\n")
            keychain = None
    if key:
        found = check_key(provider.base_url, key)
        if found.state != "refused":
            if found.state == "offline":
                say(f"{found.problem} Switchyard starts anyway, with the saved key.\n")
            assert keychain is not None
            return key, f"saved in the {keychain.name}{found.note}"
        say(f"{called(host)} no longer accepts the saved key. Paste a new one.\n")
    return _ask(provider, host, keychain)


def _accepted(base_url: str, host: str, key: str, name: str) -> str:
    found = check_key(base_url, key)
    if found.state == "refused":
        raise CannotStart(f"{name} is not accepted by {called(host)}. Is it complete?")
    if found.state == "offline":
        say(f"{found.problem} Switchyard starts anyway.\n")
    return found.note


def _ask(provider: ProviderConfig, host: str, keychain: Keychain | None) -> tuple[str, str]:
    assert provider.base_url is not None
    if not sys.stdin.isatty():
        raise CannotStart(
            f"Switchyard needs a key for {called(host)}, and there is no terminal to ask for it."
            f" Set {provider.api_key_env}, or use simulated models: switchyard start --mock"
        )
    where = f" Get one at {KEYS_PAGE}." if host == OPENROUTER else ""
    say(f"Switchyard needs your own {called(host)} key. It pays for the answers.{where}")
    if keychain is None:
        say(
            "This computer has no keychain that Switchyard can use, so the key is not saved."
            f" You will be asked again next time, unless you set {provider.api_key_env}."
        )
    else:
        say(f"It is saved in the {keychain.name}, not in a file.")
    say("No key? Press Enter to try Switchyard with simulated models, for free.\n")
    for _ in range(3):
        key = _read_hidden("Paste the key (nothing is shown): ")
        if not key:
            raise NoKeyGiven
        found = check_key(provider.base_url, key)
        if found.state == "offline":
            raise CannotStart(f"{found.problem} The key was not saved.")
        if found.state == "refused":
            say(f"{called(host)} does not accept this key. Is it complete? Try again.\n")
            continue
        say()
        if keychain is None:
            return key, f"for this run only, not saved{found.note}"
        try:
            keychain.save(host, key)
        except KeychainError as exc:
            say(f"Switchyard {exc}. The key is used for this run only.\n")
            return key, f"for this run only, not saved{found.note}"
        return key, f"saved in the {keychain.name}{found.note}"
    raise CannotStart(f"No key was accepted. You can find your keys at {KEYS_PAGE}.")


def _read_hidden(prompt: str) -> str:
    with warnings.catch_warnings():
        # getpass would go on and show the key while it is typed.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except getpass.GetPassWarning:
            raise CannotStart(
                "This terminal can't hide what you type, so Switchyard doesn't ask for the key"
                " here. Set it as an environment variable instead."
            ) from None
        except (EOFError, KeyboardInterrupt):
            say()
            raise CannotStart("Stopped. Nothing was saved.") from None


@dataclass(frozen=True)
class Checked:
    state: str  # "works", "refused", "offline" or "unknown"
    note: str = ""  # More about a key that can be used.
    problem: str = ""


def check_key(base_url: str, key: str) -> Checked:
    """Ask OpenRouter about the key. This is free and calls no model."""
    return asyncio.run(_check_key(base_url, key))


async def _check_key(base_url: str, key: str) -> Checked:
    from switchyard.providers.openai_compat import env_proxy

    url = base_url.rstrip("/") + "/key"
    name = called(urlsplit(url).netloc.lower())
    if not key.isascii() or not key.isprintable():
        return Checked("refused")  # It can't be sent in a header.
    try:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session,
            session.get(
                url,
                headers={"Authorization": f"Bearer {key}"},
                proxy=env_proxy(url),
                allow_redirects=False,  # The key goes to this address and to no other.
            ) as response,
        ):
            status = response.status
            body = await response.json(content_type=None) if status == 200 else None
    except aiohttp.ClientSSLError:
        return Checked(
            "offline",
            problem=f"The connection to {name} is not safe: its certificate can't be checked."
            " A company network or an antivirus program may be in between.",
        )
    except (aiohttp.ClientError, TimeoutError):
        return Checked("offline", problem=f"Could not reach {name}. Is this computer online?")
    except ValueError:
        return Checked("unknown", note=", not checked")
    if status == 401:
        return Checked("refused")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        # Another provider, which has no such address, or a passing problem.
        return Checked("unknown", note=", not checked")
    return Checked("works", note=f", accepted by {name}{_credit_note(data)}")


def _credit_note(data: dict[str, object]) -> str:
    left = data.get("limit_remaining")
    if isinstance(left, int | float) and left <= 0:
        return f", but its own limit there is used up: {KEYS_PAGE}"
    if data.get("is_free_tier") is True:
        return (
            f", but this account has never bought credit, which these models need: {CREDITS_PAGE}"
        )
    return ""


# --- `switchyard key` and `switchyard cap` ------------------------------------------------------


def key_command(action: str, config_path: str | None) -> int:
    keychain = open_keychain()
    if keychain is None:
        say("This computer has no keychain that Switchyard can use, so no key is saved.")
        return 0
    hosts = {OPENROUTER}
    path = Path(config_path) if config_path else home() / "switchyard.yaml"
    # A config that can't be read must not keep anyone from removing the key.
    with contextlib.suppress(OSError, ValueError, YAMLError):
        providers = load_config(path).providers.values()
        hosts |= {host_of(p) for p in providers if p.api_key_env}
    try:
        for host in sorted(hosts):
            if action == "remove":
                if keychain.remove(host):
                    say(f"The {called(host)} key is removed from the {keychain.name}.")
                    if host == OPENROUTER:
                        say(f"It still works at OpenRouter. To disable it there: {KEYS_PAGE}")
                else:
                    say(f"No {called(host)} key is saved in the {keychain.name}.")
            else:
                saved = "The" if keychain.get(host) else "No"
                say(f"{saved} {called(host)} key is saved in the {keychain.name}.")
    except KeychainError as exc:
        raise CannotStart(f"Switchyard {exc}.") from None
    return 0


def cap_command(amount: str | None) -> int:
    book = open_book()
    try:
        if amount is not None:
            book.set_cap(parse_cap(amount))
        now = book.today()
    finally:
        book.close()
    if now.cap_usd is None:
        say("There is no spending cap. To set one: switchyard cap 5")
    else:
        say(f"The spending cap is {dollars(now.cap_usd)} a day.")
    say(f"Used today: {dollars(now.known_usd)}.")
    if now.held_usd:
        say(f"Set aside for answers that are being written: {dollars(now.held_usd)}.")
    if now.unknown_usd:
        say(f"Counted for answers that were cut off (highest cost): {dollars(now.unknown_usd)}.")
    return 0


def parse_cap(amount: str) -> float | None:
    if amount == "off":
        return None
    try:
        usd = float(amount.removeprefix("$"))
    except ValueError:
        usd = math.nan
    if not (math.isfinite(usd) and usd > 0):
        raise CannotStart('Give an amount in dollars, such as "switchyard cap 5", or "off".')
    return usd
