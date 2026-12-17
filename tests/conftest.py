from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from proving_ground import redact

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "repos"
EXPECTED = ROOT / "tests" / "fixtures" / "expected"

# A value that must never appear in any output. Fake, and shaped like a real key.
CANARY = "sk_live_CANARY_9f3b2c7e1d4a6058b2e7c9d1"


class MemoryKeyring:
    """A stand-in for the `keyring` module."""

    def __init__(self):
        self.store: dict[tuple[str, str], str] = {}
        self.fail_with: Exception | None = None

    def get_keyring(self):
        return self

    def set_password(self, service, user, value):
        if self.fail_with:
            raise self.fail_with
        self.store[(service, user)] = value

    def get_password(self, service, user):
        if self.fail_with:
            raise self.fail_with
        return self.store.get((service, user))

    def delete_password(self, service, user):
        self.store.pop((service, user), None)


@pytest.fixture(autouse=True)
def _forget_secrets():
    yield
    redact.forget_all()


@pytest.fixture
def memory_keyring():
    return MemoryKeyring()


@pytest.fixture
def pg_home(tmp_path, monkeypatch):
    home = tmp_path / "pg-home"
    monkeypatch.setenv("PG_HOME", str(home))
    return home


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
        env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
             "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd)},
    ).stdout.strip()


@pytest.fixture
def fixture_repo(tmp_path):
    """Copy a fixture repo into a fresh git repository and return its path."""

    def make(name: str) -> Path:
        dest = tmp_path / name
        shutil.copytree(FIXTURES / name, dest)
        git(dest, "init", "-q", "-b", "main")
        git(dest, "add", "-A")
        git(dest, "commit", "-q", "-m", "fixture")
        return dest

    return make
