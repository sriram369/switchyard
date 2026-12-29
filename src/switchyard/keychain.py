"""Where `switchyard start` keeps the provider key: the system keychain, or nowhere (ADR 0010).

A key is saved for one host, such as "openrouter.ai", and is only ever sent there.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import keyring.backend
import keyring.core

SERVICE = "switchyard"

# Named, because an installed package can add a backend that writes plain text files.
_SYSTEM_BACKENDS = {
    "keyring.backends.macOS": "macOS Keychain",
    "keyring.backends.Windows": "Windows Credential Locker",
    "keyring.backends.SecretService": "Secret Service keychain",
    "keyring.backends.libsecret": "Secret Service keychain",
    "keyring.backends.kwallet": "KWallet",
}
# Plain text files, nothing at all, or a mix that may contain plain text files.
_REFUSED = (
    "keyrings.alt",
    "keyring.backends.fail",
    "keyring.backends.null",
    "keyring.backends.chainer",
)


class KeychainError(Exception):
    """The keychain is there, but it is locked or refused."""


@dataclass(frozen=True)
class Keychain:
    name: str
    _backend: keyring.backend.KeyringBackend

    def get(self, host: str) -> str | None:
        try:
            return self._backend.get_password(SERVICE, host)
        except Exception as exc:  # Backends raise errors of their own libraries too.
            raise KeychainError(f"could not read from the {self.name}: {_reason(exc)}") from None

    def save(self, host: str, key: str) -> None:
        try:
            self._backend.set_password(SERVICE, host, key)
        except Exception as exc:  # Backends raise errors of their own libraries too.
            raise KeychainError(f"could not save to the {self.name}: {_reason(exc)}") from None

    def remove(self, host: str) -> bool:
        """False if there was no key."""
        if self.get(host) is None:
            return False
        try:
            self._backend.delete_password(SERVICE, host)
        except Exception as exc:  # Backends raise errors of their own libraries too.
            raise KeychainError(f"could not delete from the {self.name}: {_reason(exc)}") from None
        return True


def _reason(exc: Exception) -> str:
    return str(exc) or type(exc).__name__


def open_keychain() -> Keychain | None:
    """The keychain of this computer, or None if it has none that is safe to use."""
    if os.environ.get("PYTHON_KEYRING_BACKEND"):
        # The user's own choice, for example a password manager.
        try:
            chosen = keyring.core.load_env()
        except Exception:
            return None  # A name that can't be loaded.
        if chosen is None or type(chosen).__module__.startswith(_REFUSED):
            return None
        module = type(chosen).__module__
        return Keychain(_SYSTEM_BACKENDS.get(module, "keychain you chose"), chosen)
    found = [
        backend
        for backend in keyring.backend.get_all_keyring()
        if type(backend).__module__ in _SYSTEM_BACKENDS
    ]
    if not found:
        return None
    best = max(found, key=lambda backend: backend.priority)
    return Keychain(_SYSTEM_BACKENDS[type(best).__module__], best)
