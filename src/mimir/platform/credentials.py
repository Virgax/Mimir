"""Secrets live in the OS credential store (spec section 2.6), behind one interface.

Windows: Credential Manager via `keyring` (DPAPI-protected). macOS: Keychain via `keyring`.
Credential Manager entries are limited to about 2.5 KB, so large blobs (MSAL token caches)
are stored DPAPI-encrypted on disk with their key held here. See docs/adr/0003-secret-storage.md.
"""

from __future__ import annotations

import secrets
from typing import Protocol

SERVICE_NAME = "Mimir"


class CredentialStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class KeyringStore:
    """OS credential store through `keyring`. Refuses insecure fallback backends."""

    def __init__(self, service: str = SERVICE_NAME) -> None:
        import keyring
        from keyring.backends import fail

        backend = keyring.get_keyring()
        name = type(backend).__module__ + "." + type(backend).__name__
        if isinstance(backend, fail.Keyring) or "plaintext" in name.lower():
            raise RuntimeError(f"No secure OS credential store available (backend: {name})")
        self._keyring = keyring
        self._service = service
        self.backend_name = name

    def get(self, name: str) -> str | None:
        value: str | None = self._keyring.get_password(self._service, name)
        return value

    def set(self, name: str, value: str) -> None:
        self._keyring.set_password(self._service, name, value)

    def delete(self, name: str) -> None:
        import contextlib

        import keyring.errors

        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            self._keyring.delete_password(self._service, name)


class MemoryStore:
    """In-memory store for tests and the dev sandbox. Never used in production."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def delete(self, name: str) -> None:
        self._data.pop(name, None)


API_TOKEN_NAME = "service-api-token"  # noqa: S105 - a key name, not a secret


def get_or_create_api_token(store: CredentialStore) -> str:
    """Bearer token shared by the UI client and the service. Created on first run."""
    token = store.get(API_TOKEN_NAME)
    if not token:
        token = secrets.token_urlsafe(32)
        store.set(API_TOKEN_NAME, token)
    return token


def default_store() -> CredentialStore:
    return KeyringStore()
