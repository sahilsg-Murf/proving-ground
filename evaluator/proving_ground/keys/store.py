"""The key registry: which provider has a key, and where it lives.

The registry file holds provider names, backend names and secrets-manager
references only. It never holds a value. Its default location is
``$PG_HOME/keys.json`` (``~/.config/proving-ground`` when ``PG_HOME`` is unset).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..redact import Secret
from .backends import (
    BackendError,
    KeyringBackend,
    Reference,
    default_reference_backends,
    parse_reference,
)

_PROVIDER_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


class KeyStoreError(RuntimeError):
    """A key operation failed. Messages never hold a value."""


def pg_home() -> Path:
    env = os.environ.get("PG_HOME")
    if env:
        return Path(env)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "proving-ground"


def looks_like_key(text: str) -> bool:
    """True when ``text`` looks like a credential rather than a name or a path."""
    if not text or any(c.isspace() for c in text):
        return False
    if re.match(r"^(sk|pk|xi|dg|key|api|tok|token)[-_]", text, re.I) and len(text) >= 12:
        return True
    if len(text) < 20:
        return False
    has_alpha = any(c.isalpha() for c in text)
    has_digit = any(c.isdigit() for c in text)
    return has_alpha and has_digit and "/" not in text and "://" not in text


@dataclass(frozen=True)
class KeyStatus:
    provider: str
    state: str  # "set" | "missing" | "error"
    stored_in: str | None = None
    detail: str | None = None


class KeyStore:
    def __init__(
        self,
        home: Path | None = None,
        keyring_backend: KeyringBackend | None = None,
        reference_backends: dict | None = None,
    ) -> None:
        self.home = home or pg_home()
        self._keyring = keyring_backend
        self._refs = reference_backends

    # -- registry ------------------------------------------------------------

    @property
    def registry_path(self) -> Path:
        return self.home / "keys.json"

    def _load(self) -> dict:
        try:
            return json.loads(self.registry_path.read_text())
        except FileNotFoundError:
            return {"version": 1, "providers": {}}
        except ValueError:
            raise KeyStoreError(f"{self.registry_path} is not valid JSON") from None

    def _save(self, data: dict) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        os.chmod(tmp, 0o600)
        tmp.replace(self.registry_path)

    @property
    def keyring(self) -> KeyringBackend:
        if self._keyring is None:
            self._keyring = KeyringBackend()
        return self._keyring

    @property
    def reference_backends(self) -> dict:
        if self._refs is None:
            self._refs = default_reference_backends()
        return self._refs

    @staticmethod
    def validate_provider(provider: str) -> str:
        if looks_like_key(provider):
            raise KeyStoreError(
                "that looks like a key, not a provider name. It was not stored. "
                "Rotate it with the vendor, then run `pg keys add <provider>` and paste "
                "the new key at the hidden prompt."
            )
        if not _PROVIDER_RE.match(provider):
            raise KeyStoreError("provider names are lower-case letters, digits, - and _")
        return provider

    def providers(self) -> list[str]:
        return sorted(self._load()["providers"])

    # -- writes --------------------------------------------------------------

    def add_value(self, provider: str, value: Secret) -> str:
        """Store a value in the OS keychain. Returns where it was stored."""
        self.validate_provider(provider)
        try:
            self.keyring.store(provider, value)
        except BackendError as exc:
            if "NoKeyringError" in str(exc):
                raise KeyStoreError(
                    "no OS keychain on this machine (common on servers and CI). Keep the key "
                    "in a secrets manager and register a reference instead, for example "
                    f"`pg keys add {provider} --ref aws-sm://<secret-name>`."
                ) from None
            raise KeyStoreError(str(exc)) from None
        data = self._load()
        data["providers"][provider] = {
            "backend": "keyring",
            "added": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._save(data)
        return f"{self.keyring.describe()} as proving-ground/{provider}"

    def add_reference(self, provider: str, uri: str) -> str:
        """Register a secrets-manager reference. The value is not read here."""
        self.validate_provider(provider)
        try:
            ref = parse_reference(uri)
        except BackendError as exc:
            raise KeyStoreError(str(exc)) from None
        data = self._load()
        data["providers"][provider] = {
            "backend": ref.scheme,
            "ref": ref.uri,
            "added": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self._save(data)
        return f"{ref.label} reference {ref.uri}"

    def remove(self, provider: str) -> bool:
        self.validate_provider(provider)
        data = self._load()
        entry = data["providers"].pop(provider, None)
        if entry is None:
            return False
        if entry.get("backend") == "keyring":
            try:
                self.keyring.delete(provider)
            except BackendError as exc:
                raise KeyStoreError(str(exc)) from None
        self._save(data)
        return True

    # -- reads ---------------------------------------------------------------

    def _stored_in(self, entry: dict) -> str:
        if entry.get("backend") == "keyring":
            return self.keyring.describe()
        return Reference(entry["backend"], entry.get("ref", "")).label

    def resolve(self, provider: str) -> Secret | None:
        """Return the value for use inside this process, or None if missing.

        Callers must pass the result straight to an outgoing request and must not
        print, log or store it.
        """
        entry = self._load()["providers"].get(provider)
        if entry is None:
            return None
        try:
            if entry["backend"] == "keyring":
                return self.keyring.resolve(provider)
            ref = parse_reference(entry["ref"])
            return self.reference_backends[ref.scheme].resolve(ref)
        except BackendError as exc:
            raise KeyStoreError(str(exc)) from None

    def status(self, provider: str) -> KeyStatus:
        entry = self._load()["providers"].get(provider)
        if entry is None:
            return KeyStatus(provider, "missing")
        stored_in = self._stored_in(entry)
        try:
            value = self.resolve(provider)
        except KeyStoreError as exc:
            return KeyStatus(provider, "error", stored_in, str(exc))
        if value is None:
            return KeyStatus(provider, "missing", stored_in, "registered but empty")
        return KeyStatus(provider, "set", stored_in)
