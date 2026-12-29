"""A keychain in a file, for tests only. Chosen with PYTHON_KEYRING_BACKEND, so that no test ever
opens the real one."""

from __future__ import annotations

import json
import os
from pathlib import Path

from keyring.backend import KeyringBackend
from keyring.errors import KeyringLocked


class Keyring(KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def _file(self) -> Path:
        return Path(os.environ["FAKE_KEYCHAIN_FILE"])

    def _all(self) -> dict[str, str]:
        if os.environ.get("FAKE_KEYCHAIN_LOCKED"):
            raise KeyringLocked("the user said no")
        return dict(json.loads(self._file().read_text())) if self._file().exists() else {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._all().get(f"{service}/{username}")

    def set_password(self, service: str, username: str, password: str) -> None:
        self._file().write_text(json.dumps({**self._all(), f"{service}/{username}": password}))

    def delete_password(self, service: str, username: str) -> None:
        saved = self._all()
        del saved[f"{service}/{username}"]
        self._file().write_text(json.dumps(saved))
