"""Run the real git hooks in a throwaway repository."""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    shutil.copytree(REPO_ROOT / ".githooks", tmp_path / ".githooks")
    shutil.copytree(REPO_ROOT / "scripts" / "hooks", tmp_path / "scripts" / "hooks")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.invalid")
    _git(tmp_path, "config", "core.hooksPath", ".githooks")
    return tmp_path


def test_pre_commit_blocks_staged_secret(repo: Path) -> None:
    (repo / "config.py").write_text("TOKEN = '" + "gh" + "p_" + "Z" * 36 + "'\n")
    _git(repo, "add", "config.py")
    result = _git(repo, "commit", "-m", "Add config\n\nTask: TASK-0001", check=False)
    assert result.returncode != 0
    assert "github_token" in result.stderr


def test_clean_commit_succeeds_and_warns_without_trailer(repo: Path) -> None:
    (repo / "config.py").write_text("TOKEN = os.environ['TOKEN']\n")
    _git(repo, "add", "config.py")
    result = _git(repo, "commit", "-m", "Add config", check=False)
    assert result.returncode == 0, result.stderr
    assert "no traceability trailer" in result.stderr
