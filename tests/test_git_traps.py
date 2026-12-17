"""Stage 0 traps from the dry run: stale default branch, wrong branch checked out."""

from proving_ground.catalog import load_catalog
from proving_ground.setup.repo import analyse_repo

from .conftest import git


def _stale_repo(fixture_repo):
    repo = fixture_repo("pipecat_clean")
    # Rewrite history: main never had bot.py; production added it in later commits.
    git(repo, "rm", "-q", "--cached", "bot.py")
    (repo / "bot.py").rename(repo / "bot.py.keep")
    git(repo, "commit", "-q", "--amend", "-m", "old main")
    git(repo, "switch", "-q", "-c", "production")
    (repo / "bot.py.keep").rename(repo / "bot.py")
    git(repo, "add", "bot.py")
    git(repo, "commit", "-q", "-m", "add runner")
    for i in range(3):
        (repo / f"change{i}.txt").write_text(str(i))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", f"change {i}")
    return repo


def _codes(scan):
    return {f.code: f for f in scan.findings}


def test_stale_default_branch_is_found(fixture_repo):
    repo = _stale_repo(fixture_repo)
    scan = analyse_repo(repo, load_catalog(), deployed_branch="production")
    f = _codes(scan)["stale_default_branch"]
    assert "main is 4 commits behind production" in f.detail
    assert "lacks bot.py" in f.detail
    assert "other_branch_checked_out" not in _codes(scan)


def test_deployed_branch_is_read_from_git_when_another_is_checked_out(fixture_repo):
    repo = _stale_repo(fixture_repo)
    git(repo, "switch", "-q", "main")
    scan = analyse_repo(repo, load_catalog(), deployed_branch="production")
    codes = _codes(scan)
    assert codes["other_branch_checked_out"].severity == "info"
    assert "stale_default_branch" in codes
    # bot.py exists only on production, so finding it proves production was read
    assert scan.entry_points == ["bot.py"]
    assert {s.vendor for s in scan.primary_services()} == {"deepgram", "elevenlabs"}
    # the checkout was left alone
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert git(repo, "status", "--porcelain") == ""
    assert not (repo / "bot.py").exists()


def test_unconfirmed_deployed_branch_asks(fixture_repo):
    repo = _stale_repo(fixture_repo)
    git(repo, "switch", "-q", "main")
    scan = analyse_repo(repo, load_catalog())
    assert _codes(scan)["deployed_branch_unknown"].severity == "decide"


def test_missing_deployed_branch(fixture_repo):
    repo = fixture_repo("pipecat_clean")
    scan = analyse_repo(repo, load_catalog(), deployed_branch="release")
    assert "deployed_branch_missing" in _codes(scan)
