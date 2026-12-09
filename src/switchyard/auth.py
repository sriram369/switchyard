"""Client API keys. The gateway spends real money, so it never runs open by accident."""

from __future__ import annotations

import hmac
import os

from switchyard.config import AuthConfig


class AuthError(Exception):
    pass


class KeyRing:
    def __init__(self, keys: dict[str, str], *, required: bool) -> None:
        self._keys = keys  # key -> client name
        self.required = required

    @classmethod
    def from_config(cls, config: AuthConfig, environ: dict[str, str] | None = None) -> KeyRing:
        env = os.environ if environ is None else environ
        keys = parse_keys(env.get(config.keys_env, ""))
        if config.required and not keys:
            raise AuthError(
                f"auth is required but {config.keys_env} is empty; set it to "
                '"name:key,..." or set auth.required: false for local development'
            )
        return cls(keys, required=config.required)

    def client_for(self, authorization: str | None) -> str | None:
        """Return the client name for a valid bearer token, None when auth is off and no token was
        sent. Raise AuthError otherwise."""
        if not authorization:
            if self.required:
                raise AuthError("missing Authorization: Bearer <key>")
            return None
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise AuthError("Authorization must be 'Bearer <key>'")
        for key, name in self._keys.items():
            if hmac.compare_digest(key.encode(), token.strip().encode()):
                return name
        if self.required or self._keys:
            raise AuthError("invalid API key")
        return None


def parse_keys(raw: str) -> dict[str, str]:
    keys: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        name, sep, key = item.partition(":")
        if not sep or not name or len(key) < 16:
            raise AuthError("each API key entry must be name:key with a key of 16+ characters")
        if key in keys:
            raise AuthError(f"duplicate API key for {name!r}")
        keys[key] = name
    return keys
