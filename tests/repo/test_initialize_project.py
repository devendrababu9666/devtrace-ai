from pathlib import Path

import pytest

import scripts.initialize_project as init
from scripts.initialize_project import choose_venv_dir, ensure_env_file, find_tool, resolve_data_dir

# --- DEF-0001 regression tests -------------------------------------------------------------

def test_find_tool_prefers_exe_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    paths = {"docker": "C:/bin/docker", "docker.exe": "C:/bin/docker.exe"}
    monkeypatch.setattr(init.shutil, "which", paths.get)
    assert find_tool("docker", is_windows=True) == "C:/bin/docker.exe"
    assert find_tool("docker", is_windows=False) == "C:/bin/docker"


def test_tool_report_survives_unrunnable_tool(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text("#!/bin/sh\n")  # a script CreateProcess / exec cannot run directly

    def broken_run(cmd, **kwargs):
        raise OSError(193, "%1 is not a valid Win32 application")

    monkeypatch.setattr(init, "find_tool", lambda name, is_windows=False: str(fake))
    monkeypatch.setattr(init, "_run", broken_run)
    rows = dict(init.tool_report())
    assert rows["docker"].startswith("ERROR")
    assert rows["docker daemon"] == "NOT RUNNING"


def test_data_dir_defaults_to_sibling_of_repo(tmp_path: Path) -> None:
    repo = tmp_path / "devtrace-ai"
    repo.mkdir()
    assert resolve_data_dir(repo, {}) == (tmp_path / "engineering-data").resolve()


def test_data_dir_override(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    target = tmp_path / "elsewhere"
    assert resolve_data_dir(repo, {"DEVTRACE_DATA_DIR": str(target)}) == target.resolve()


@pytest.mark.parametrize("inside", [".", "engineering-data", "sub/dir"])
def test_data_dir_inside_repo_is_rejected(tmp_path: Path, inside: str) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError, match="outside the repository"):
        resolve_data_dir(repo, {"DEVTRACE_DATA_DIR": str(repo / inside)})


def test_venv_env_override_wins(tmp_path: Path) -> None:
    assert choose_venv_dir(tmp_path, {"DEVTRACE_VENV": str(tmp_path / "v")}, True, False) == tmp_path / "v"


def test_venv_local_when_path_is_short() -> None:
    repo = Path("C:/src/devtrace-ai")
    assert choose_venv_dir(repo, {}, True, False) == repo / ".venv"


def test_venv_moves_out_of_long_windows_path() -> None:
    repo = Path("C:/" + "x" * 190 + "/devtrace-ai")
    venv = choose_venv_dir(repo, {}, True, False)
    assert venv == Path.home() / ".venvs" / "devtrace-ai"


def test_venv_stays_local_when_long_paths_enabled() -> None:
    repo = Path("C:/" + "x" * 190 + "/devtrace-ai")
    assert choose_venv_dir(repo, {}, True, True) == repo / ".venv"


def test_env_file_created_once(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("A=\n")
    assert ensure_env_file(tmp_path) is True
    (tmp_path / ".env").write_text("A=local\n")
    assert ensure_env_file(tmp_path) is False
    assert (tmp_path / ".env").read_text() == "A=local\n"
