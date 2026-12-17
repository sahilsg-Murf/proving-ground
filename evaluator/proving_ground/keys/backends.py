"""Where key values live. Each backend resolves a value inside this process only.

Every error raised from here is a :class:`BackendError` whose message has been
scrubbed and whose cause chain is dropped, so a library error that quotes a
value cannot reach the terminal.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from ..redact import Secret, scrub

KEYRING_SERVICE = "proving-ground"


class BackendError(RuntimeError):
    """A backend could not store or resolve a key. The message never holds a value."""


def _safe(exc: BaseException, what: str) -> BackendError:
    return BackendError(f"{what}: {type(exc).__name__}: {scrub(str(exc))}")


# --- OS keychain -----------------------------------------------------------


class KeyringBackend:
    name = "keyring"

    def __init__(self, keyring_module=None) -> None:
        if keyring_module is None:
            import keyring as keyring_module  # noqa: PLC0415
        self._kr = keyring_module

    def describe(self) -> str:
        try:
            backend = self._kr.get_keyring()
            label = type(backend).__name__
        except Exception:  # noqa: BLE001
            label = "keyring"
        friendly = {
            "Keyring": "OS keychain",
            "KeychainKeyring": "macOS Keychain",
            "WinVaultKeyring": "Windows Credential Manager",
            "SecretServiceKeyring": "Secret Service",
        }
        return friendly.get(label, f"OS keychain ({label})")

    def store(self, provider: str, value: Secret) -> None:
        try:
            self._kr.set_password(KEYRING_SERVICE, provider, value.reveal())
        except Exception as exc:  # noqa: BLE001
            raise _safe(exc, "could not write to the keychain") from None

    def resolve(self, provider: str) -> Secret | None:
        try:
            raw = self._kr.get_password(KEYRING_SERVICE, provider)
        except Exception as exc:  # noqa: BLE001
            raise _safe(exc, "could not read the keychain") from None
        return Secret(raw) if raw else None

    def delete(self, provider: str) -> None:
        try:
            self._kr.delete_password(KEYRING_SERVICE, provider)
        except Exception as exc:  # noqa: BLE001
            # Deleting a key that is already gone is not an error.
            if "not found" in str(exc).lower() or type(exc).__name__ == "PasswordDeleteError":
                return
            raise _safe(exc, "could not delete from the keychain") from None


# --- Secrets-manager references --------------------------------------------


@dataclass(frozen=True)
class Reference:
    """A pointer to a value held elsewhere. Safe to store and print."""

    scheme: str
    uri: str

    @property
    def label(self) -> str:
        return {
            "aws-sm": "AWS Secrets Manager",
            "gcp-sm": "GCP Secret Manager",
            "vault": "HashiCorp Vault",
            "op": "1Password",
        }[self.scheme]


SCHEMES = ("aws-sm", "gcp-sm", "vault", "op")


def parse_reference(uri: str) -> Reference:
    scheme = uri.split("://", 1)[0] if "://" in uri else ""
    if scheme not in SCHEMES:
        raise BackendError(
            "a reference must start with one of: " + ", ".join(f"{s}://" for s in SCHEMES)
        )
    if len(uri) <= len(scheme) + 3:
        raise BackendError("the reference is empty")
    return Reference(scheme, uri)


def _split_field(rest: str) -> tuple[str, str | None]:
    if "#" in rest:
        path, field = rest.split("#", 1)
        return path, field or None
    return rest, None


def _pick_field(raw: str, field: str | None, where: str) -> str:
    if field is None:
        return raw
    try:
        data = json.loads(raw)
    except ValueError:
        raise BackendError(f"{where} is not JSON, so field '{field}' cannot be read") from None
    if not isinstance(data, dict) or field not in data:
        raise BackendError(f"{where} has no field '{field}'")
    return str(data[field])


class AwsSecretsManager:
    """``aws-sm://<name-or-arn>[#json-field][?region=ap-south-1]``"""

    def __init__(self, client_factory=None) -> None:
        self._factory = client_factory

    def _client(self, region: str | None):
        if self._factory is not None:
            return self._factory(region)
        try:
            import boto3  # noqa: PLC0415
        except ImportError:
            raise BackendError(
                "AWS references need boto3: install proving-ground[aws]"
            ) from None
        return boto3.client("secretsmanager", region_name=region)

    def resolve(self, ref: Reference) -> Secret:
        parsed = urlparse(ref.uri)
        rest = ref.uri[len("aws-sm://") :].split("?", 1)[0]
        secret_id, field = _split_field(rest)
        region = parse_qs(parsed.query).get("region", [None])[0]
        try:
            resp = self._client(region).get_secret_value(SecretId=secret_id)
        except BackendError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _safe(exc, f"AWS Secrets Manager could not read {secret_id}") from None
        raw = resp.get("SecretString")
        if not raw:
            raise BackendError(f"{secret_id} has no SecretString")
        return Secret(_pick_field(raw, field, secret_id))


class GcpSecretManager:
    """``gcp-sm://projects/<p>/secrets/<s>/versions/<v>[#json-field]``"""

    def __init__(self, client=None) -> None:
        self._client = client

    def resolve(self, ref: Reference) -> Secret:
        name, field = _split_field(ref.uri[len("gcp-sm://") :])
        client = self._client
        if client is None:
            try:
                from google.cloud import secretmanager  # noqa: PLC0415
            except ImportError:
                raise BackendError(
                    "GCP references need google-cloud-secret-manager: "
                    "install proving-ground[gcp]"
                ) from None
            client = secretmanager.SecretManagerServiceClient()
        try:
            resp = client.access_secret_version(name=name)
            raw = resp.payload.data.decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            raise _safe(exc, f"GCP Secret Manager could not read {name}") from None
        return Secret(_pick_field(raw, field, name))


class VaultBackend:
    """``vault://<mount>/<path>#<field>`` (KV v2; VAULT_ADDR and VAULT_TOKEN from the env)."""

    def __init__(self, client=None) -> None:
        self._client = client

    def resolve(self, ref: Reference) -> Secret:
        rest, field = _split_field(ref.uri[len("vault://") :])
        if not field:
            raise BackendError("a vault reference needs a #field")
        mount, _, path = rest.partition("/")
        client = self._client
        if client is None:
            try:
                import hvac  # noqa: PLC0415
            except ImportError:
                raise BackendError(
                    "Vault references need hvac: install proving-ground[vault]"
                ) from None
            client = hvac.Client()
        try:
            resp = client.secrets.kv.v2.read_secret_version(path=path, mount_point=mount)
            data = resp["data"]["data"]
        except Exception as exc:  # noqa: BLE001
            raise _safe(exc, f"Vault could not read {rest}") from None
        if field not in data:
            raise BackendError(f"{rest} has no field '{field}'")
        return Secret(str(data[field]))


class OnePasswordBackend:
    """``op://<vault>/<item>/<field>`` resolved with the ``op read`` CLI."""

    def __init__(self, runner=None) -> None:
        self._run = runner or subprocess.run

    def resolve(self, ref: Reference) -> Secret:
        try:
            proc = self._run(
                ["op", "read", "--no-newline", ref.uri],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except FileNotFoundError:
            raise BackendError("1Password references need the `op` CLI on PATH") from None
        except Exception as exc:  # noqa: BLE001
            raise _safe(exc, "the 1Password CLI failed") from None
        out = proc.stdout or ""
        if proc.returncode != 0 or not out:
            if out:
                Secret(out)  # register so the scrubber hides it in the message below
            raise BackendError(f"op read failed for {ref.uri}: {scrub(proc.stderr or '').strip()}")
        return Secret(out)


def default_reference_backends() -> dict:
    return {
        "aws-sm": AwsSecretsManager(),
        "gcp-sm": GcpSecretManager(),
        "vault": VaultBackend(),
        "op": OnePasswordBackend(),
    }
