import io
import json
import urllib.error

import pytest
from click.testing import CliRunner

from proving_ground import cli
from proving_ground.keys import KeyStore, KeyStoreError, looks_like_key
from proving_ground.keys.backends import (
    AwsSecretsManager,
    BackendError,
    KeyringBackend,
    OnePasswordBackend,
    parse_reference,
)
from proving_ground.keys.probe import scope_test
from proving_ground.redact import Secret

from .conftest import CANARY


@pytest.fixture
def store(pg_home, memory_keyring):
    aws_values = {"prod/elevenlabs": json.dumps({"api_key": CANARY}), "prod/raw": CANARY}

    class FakeAws:
        def get_secret_value(self, SecretId):
            if SecretId not in aws_values:
                raise RuntimeError(f"ResourceNotFoundException: {SecretId}")
            return {"SecretString": aws_values[SecretId]}

    return KeyStore(
        home=pg_home,
        keyring_backend=KeyringBackend(memory_keyring),
        reference_backends={"aws-sm": AwsSecretsManager(lambda region: FakeAws())},
    )


def test_add_check_remove_keyring(store, memory_keyring):
    where = store.add_value("sarvam", Secret(CANARY))
    assert "proving-ground/sarvam" in where
    assert store.status("sarvam").state == "set"
    assert store.status("murf").state == "missing"
    # the registry never holds a value
    assert CANARY not in store.registry_path.read_text()
    assert memory_keyring.store[("proving-ground", "sarvam")] == CANARY
    assert store.remove("sarvam") is True
    assert store.status("sarvam").state == "missing"
    assert ("proving-ground", "sarvam") not in memory_keyring.store


def test_registry_file_is_private(store):
    store.add_value("murf", Secret(CANARY))
    assert oct(store.registry_path.stat().st_mode & 0o777) == "0o600"


def test_aws_reference_with_field(store):
    store.add_reference("elevenlabs", "aws-sm://prod/elevenlabs#api_key?region=ap-south-1")
    st = store.status("elevenlabs")
    assert st.state == "set" and st.stored_in == "AWS Secrets Manager"
    assert store.resolve("elevenlabs").reveal() == CANARY
    assert CANARY not in store.registry_path.read_text()


def test_aws_reference_missing_secret_is_error_without_value(store):
    store.add_reference("deepgram", "aws-sm://prod/nope")
    st = store.status("deepgram")
    assert st.state == "error"
    assert "ResourceNotFoundException" in st.detail


def test_bad_reference_scheme(store):
    with pytest.raises(KeyStoreError):
        store.add_reference("murf", "s3://bucket/key")


def test_provider_name_that_looks_like_a_key_is_refused(store):
    with pytest.raises(KeyStoreError) as exc:
        store.add_value(CANARY, Secret("whatever-value"))
    assert CANARY not in str(exc.value)
    assert "Rotate" in str(exc.value)


def test_keyring_error_message_is_scrubbed(store, memory_keyring):
    memory_keyring.fail_with = RuntimeError(f"backend refused {CANARY}")
    with pytest.raises(KeyStoreError) as exc:
        store.add_value("murf", Secret(CANARY))
    assert CANARY not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None or \
        CANARY not in repr(exc.value.__context__)


def test_one_password_failure_does_not_echo_value():
    class Proc:
        returncode = 1
        stdout = CANARY
        stderr = f"partial read {CANARY}"

    backend = OnePasswordBackend(runner=lambda *a, **k: Proc())
    with pytest.raises(BackendError) as exc:
        backend.resolve(parse_reference("op://Eng/ElevenLabs/credential"))
    assert CANARY not in str(exc.value)


@pytest.mark.parametrize("text,expected", [
    ("sk_live_abcdef1234567", True),
    ("a8f3e2d1c4b5a6978877665544332211", True),
    ("elevenlabs", False),
    ("aws-sm://prod/elevenlabs", False),
    ("murf", False),
])
def test_looks_like_key(text, expected):
    assert looks_like_key(text) is expected


# -- scope tests ----------------------------------------------------------------


class _Resp:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_scope_test_puts_key_in_header_only():
    seen = {}

    def opener(req, timeout):
        seen["header"] = req.get_header("Xi-api-key")
        seen["url"] = req.full_url
        return _Resp(200)

    spec = {"url": "https://api.example.test/v1/models", "header": "xi-api-key"}
    res = scope_test("elevenlabs", spec, Secret(CANARY), opener=opener)
    assert res.state == "passed"
    assert seen["header"] == CANARY and CANARY not in seen["url"]
    assert CANARY not in repr(res)


def test_scope_test_rejected_and_errors_are_scrubbed():
    def rejected(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, f"bad key {CANARY}", {}, io.BytesIO())

    spec = {"url": "https://api.example.test/", "header": "Authorization", "prefix": "Token "}
    assert scope_test("deepgram", spec, Secret(CANARY), opener=rejected).state == "rejected"

    def boom(req, timeout):
        raise OSError(f"proxy said: Authorization: Token {CANARY}")

    res = scope_test("deepgram", spec, Secret(CANARY), opener=boom)
    assert res.state == "error" and CANARY not in res.detail


def test_scope_test_not_available_without_spec():
    assert scope_test("krisp", None, Secret(CANARY)).state == "not available"


# -- CLI ----------------------------------------------------------------------


@pytest.fixture
def cli_env(pg_home, memory_keyring, monkeypatch):
    monkeypatch.setattr("proving_ground.keys.store.KeyringBackend",
                        lambda: KeyringBackend(memory_keyring))
    return CliRunner()


def test_cli_add_from_stdin_and_check_never_print_value(cli_env):
    r = cli_env.invoke(cli.main, ["keys", "add", "sarvam", "--stdin"], input=CANARY + "\n")
    assert r.exit_code == 0, r.output
    assert "stored in" in r.output and CANARY not in r.output
    r = cli_env.invoke(cli.main, ["keys", "check"])
    assert r.exit_code == 0
    assert "sarvam ok" in r.output and CANARY not in r.output
    r = cli_env.invoke(cli.main, ["keys", "check", "--json"])
    assert CANARY not in r.output and json.loads(r.output)[0]["key"] == "set"


def test_cli_check_missing_exits_nonzero(cli_env):
    r = cli_env.invoke(cli.main, ["keys", "check", "azure"])
    assert r.exit_code == 2 and "azure missing" in r.output


def test_cli_refuses_key_as_argument(cli_env):
    r = cli_env.invoke(cli.main, ["keys", "add", "sarvam", CANARY])
    assert r.exit_code == 1
    assert CANARY not in r.output
    assert "rotate" in r.output.lower()
    assert KeyStore().status("sarvam").state == "missing"


def test_cli_refuses_key_as_provider_name(cli_env):
    r = cli_env.invoke(cli.main, ["keys", "add", CANARY, "--stdin"], input="x\n")
    assert r.exit_code == 1 and CANARY not in r.output


def test_cli_remove(cli_env):
    cli_env.invoke(cli.main, ["keys", "add", "murf", "--stdin"], input=CANARY + "\n")
    r = cli_env.invoke(cli.main, ["keys", "remove", "murf"])
    assert r.exit_code == 0 and "removed murf" in r.output


def test_cli_add_reference(cli_env):
    r = cli_env.invoke(cli.main, ["keys", "add", "elevenlabs", "--ref",
                                  "aws-sm://prod/elevenlabs#api_key"])
    assert r.exit_code == 0 and "AWS Secrets Manager" in r.output


def test_no_keychain_points_to_references(store, memory_keyring):
    class NoKeyringError(Exception):
        pass

    memory_keyring.fail_with = NoKeyringError("No recommended backend was available.")
    with pytest.raises(KeyStoreError) as exc:
        store.add_value("murf", Secret(CANARY))
    assert "--ref aws-sm://" in str(exc.value) and CANARY not in str(exc.value)
