"""`switchyard start` as a new user meets it: a terminal, an empty folder, a fresh home.

By default the command from this source tree runs. To test an installed wheel instead, set
SWITCHYARD_BIN to its `switchyard` program (CI does).
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fake_openrouter import BROKE, GOOD
from test_gateway_process import free_port, wait

if sys.platform == "win32":
    pytest.skip("needs a Unix terminal", allow_module_level=True)

import fcntl
import pty
import termios

pytestmark = pytest.mark.e2e
FAKES = Path(__file__).resolve().parents[1] / "fakes"
COMMAND = (
    [os.environ["SWITCHYARD_BIN"]]
    if os.environ.get("SWITCHYARD_BIN")
    else [sys.executable, "-m", "switchyard.cli"]
)
QUESTION = {"model": "smart", "messages": [{"role": "user", "content": "hi"}]}


def own_terminal() -> None:
    """Runs in the new process, before the program."""
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)  # getpass opens it as /dev/tty.
    # Tests that run in the background of a shell ignore Ctrl+C, and the program would inherit that.
    signal.signal(signal.SIGINT, signal.SIG_DFL)


class Terminal:
    """A program in a real terminal, so that hidden input is really hidden."""

    def __init__(self, args: list[str], cwd: Path, env: dict[str, str]) -> None:
        self._fd, theirs = pty.openpty()
        self._process = subprocess.Popen(
            args, cwd=cwd, env=env, stdin=theirs, stdout=theirs, stderr=theirs,
            start_new_session=True,
            preexec_fn=own_terminal,
        )  # fmt: skip
        os.close(theirs)
        self.screen = ""
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        while True:
            try:
                data = os.read(self._fd, 4096)
            except OSError:
                return
            if not data:
                return
            self.screen += data.decode(errors="replace")

    def wait_for(self, text: str) -> None:
        for _ in range(400):
            if text in self.screen:
                return
            time.sleep(0.05)
        raise AssertionError(f"{text!r} never appeared in:\n{self.screen}")

    def type(self, text: str) -> None:
        os.write(self._fd, text.encode())

    def end(self, how: int = signal.SIGINT) -> int:
        self._process.send_signal(how)
        return self.wait()

    def wait(self) -> int:
        code = self._process.wait(10)
        self._reader.join(2)
        os.close(self._fd)
        return code


class Computer:
    """A user's computer with nothing on it, and OpenRouter on the other end."""

    def __init__(self, tmp: Path) -> None:
        self.home, self.folder = tmp / "fresh-home", tmp / "empty"
        self.home.mkdir()
        self.folder.mkdir()
        self.up_port, self.port = free_port(), free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.keychain = tmp / "fake-keychain.json"
        self.env = {
            "HOME": str(self.home),
            "PATH": "/usr/bin:/bin",
            "TERM": "dumb",
            "PYTHONPATH": str(FAKES),
            "PYTHON_KEYRING_BACKEND": "fake_keychain.Keyring",
            "FAKE_KEYCHAIN_FILE": str(self.keychain),
            "SWITCHYARD_LOG_LEVEL": "DEBUG",  # The key must not be in the most talkative log.
            # Someone's own project. `start` must leave them alone.
            "DATABASE_URL": "postgresql://nobody@127.0.0.1:1/x",
            "REDIS_URL": "redis://127.0.0.1:1/0",
        }
        self.config = tmp / "test-config.yaml"

    def start(self, *args: str) -> Terminal:
        command = [*COMMAND, "start", "--port", str(self.port), *args]
        return Terminal(command, self.folder, self.env)

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*COMMAND, *args], cwd=self.folder, env=self.env, capture_output=True, text=True,
            stdin=subprocess.DEVNULL, timeout=30,
        )  # fmt: skip

    def point_at_fake(self) -> None:
        """The starter config that the program writes itself, with another address."""
        text = self.run_init()
        fake = f"http://127.0.0.1:{self.up_port}/api/v1"
        assert "https://openrouter.ai/api/v1" in text
        self.config.write_text(text.replace("https://openrouter.ai/api/v1", fake))

    def run_init(self) -> str:
        made = self.config.with_suffix(".made")
        assert self.run("init", "--config", str(made)).returncode == 0
        return made.read_text()

    def ask(self, **extra: object) -> httpx.Response:
        return httpx.post(f"{self.url}/v1/chat/completions", json={**QUESTION, **extra}, timeout=20)

    def files_with(self, text: str) -> list[Path]:
        places = (self.home, self.folder)
        found = [p for place in places for p in place.rglob("*") if p.is_file()]
        return [p for p in found if text in p.read_text("latin-1")]


@pytest.fixture
def computer(tmp_path: Path) -> Iterator[Computer]:
    computer = Computer(tmp_path)
    upstream = subprocess.Popen(
        [sys.executable, str(FAKES / "fake_openrouter.py"), str(computer.up_port)],
        env={**os.environ, "PYTHONPATH": ""},
    )
    wait(f"http://127.0.0.1:{computer.up_port}/")
    computer.point_at_fake()
    yield computer
    upstream.kill()
    upstream.wait()


def test_from_nothing_to_a_first_real_answer(computer: Computer) -> None:
    terminal = computer.start("--config", str(computer.config))
    terminal.wait_for("nothing is shown")
    terminal.type(GOOD + "\n")
    terminal.wait_for("In your app, change the address")
    assert f'base_url="{computer.url}/v1"' in terminal.screen
    wait(f"{computer.url}/healthz")

    # The command that it prints for a first question works as it is. The second time, the saved
    # answer comes back for free.
    printed = re.search(r"curl -i .*\}'", terminal.screen.replace("\r\n", "\n"))
    assert printed is not None
    for cache in ("miss", "hit"):
        answer = subprocess.run(
            ["/bin/sh", "-c", printed.group()], capture_output=True, text=True, timeout=20
        )
        assert "200 OK" in answer.stdout
        assert "Hello from the fake OpenRouter." in answer.stdout
        assert f"x-switchyard-cache: {cache}" in answer.stdout

    status = httpx.get(f"{computer.url}/status/data.json").json()
    assert status["today"]["known_usd"] == pytest.approx(0.002)
    assert httpx.get(computer.url).text.startswith("<!doctype html>")
    assert terminal.end() == 0
    assert "Switchyard stopped." in terminal.screen
    assert "Traceback" not in terminal.screen

    # The key is in the keychain and nowhere else.
    assert GOOD not in terminal.screen
    assert GOOD in computer.keychain.read_text()
    assert computer.files_with(GOOD) == []
    assert list(computer.folder.iterdir()) == []

    # The second time, it doesn't ask.
    terminal = computer.start("--config", str(computer.config))
    terminal.wait_for("In your app, change the address")
    assert "nothing is shown" not in terminal.screen
    assert "$0.00 used today" not in terminal.screen
    terminal.end()
    assert "removed" in computer.run("key", "remove", "--config", str(computer.config)).stdout
    assert GOOD not in computer.keychain.read_text()


def test_the_real_starter_config_is_written_and_mock_needs_nothing(computer: Computer) -> None:
    refused = computer.run("start", "--port", str(computer.port))
    assert refused.returncode == 1
    assert "there is no terminal to ask" in refused.stderr
    assert "switchyard start --mock" in refused.stderr
    written = (computer.home / ".switchyard" / "switchyard.yaml").read_text()
    assert "https://openrouter.ai/api/v1" in written
    terminal = computer.start("--mock")
    terminal.wait_for("nothing costs money")
    wait(f"{computer.url}/healthz")
    assert computer.ask().status_code == 200
    assert httpx.get(f"{computer.url}/status/data.json").json()["simulated"] is True
    assert terminal.end() == 0
    assert "Used today: $0.00." in computer.run("cap").stdout  # Simulated money isn't money.


def test_the_cap_holds_after_the_program_is_killed(computer: Computer) -> None:
    computer.env["OPENROUTER_API_KEY"] = GOOD
    terminal = computer.start("--config", str(computer.config))
    terminal.wait_for("from OPENROUTER_API_KEY")
    wait(f"{computer.url}/healthz")
    assert computer.ask().status_code == 200
    assert computer.run("cap", "0.10").returncode == 0  # While it runs.
    refused = computer.ask()
    assert refused.status_code == 402
    assert "of today's $0.10 spending cap" in refused.json()["error"]["message"]
    assert terminal.end(signal.SIGKILL) == -signal.SIGKILL

    terminal = computer.start("--config", str(computer.config))
    terminal.wait_for("$0.10 a day, $0.002 used today")
    wait(f"{computer.url}/healthz")
    assert computer.ask().status_code == 402
    terminal.end()
    assert GOOD not in terminal.screen
    assert not computer.keychain.exists()


def test_a_wrong_key_no_credit_and_a_taken_port(computer: Computer) -> None:
    computer.env["OPENROUTER_API_KEY"] = "sk-or-mistyped"
    config = ("--config", str(computer.config))
    wrong = computer.run("start", *config, "--port", str(computer.port))
    assert wrong.returncode == 1
    assert "The key in OPENROUTER_API_KEY is not accepted" in wrong.stderr
    assert "sk-or-mistyped" not in wrong.stdout + wrong.stderr

    computer.env["OPENROUTER_API_KEY"] = BROKE
    terminal = computer.start(*config)
    terminal.wait_for("In your app")
    wait(f"{computer.url}/healthz")
    assert "no credit left" in computer.ask().json()["error"]["message"]
    second = computer.run("start", *config, "--port", str(computer.port))
    assert second.returncode == 1
    assert f"already running on port {computer.port}" in second.stderr
    terminal.end()
    assert BROKE not in terminal.screen


def test_ctrl_c_works_from_the_first_moment(computer: Computer) -> None:
    terminal = computer.start("--mock")
    terminal.wait_for("Ctrl+C stops it")
    assert httpx.get(f"{computer.url}/healthz").status_code == 200  # "Running" is true.
    assert terminal.end() == 0
    terminal = computer.start("--config", str(computer.config))
    terminal.wait_for("nothing is shown")
    terminal.type("\x03")  # At the question for the key.
    assert terminal.wait() == 1
    assert "Nothing was saved" in terminal.screen
    assert "Traceback" not in terminal.screen
