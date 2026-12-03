"""Idempotent first-time setup for a DevTrace AI checkout.

    python scripts/initialize_project.py [--no-venv]

Steps: git hooks + long paths, Python virtualenv, dataset output folder outside the repo,
local .env from .env.example, and a report of available tools.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_SUBDIRS = ("raw", "normalized", "state", "metadata", "validation", "approvals", "batches", "dashboard")
# Deepest path pip creates inside a venv is roughly this long; with Windows long paths disabled,
# repo path + this must stay under 260 characters (observed failure during M0, see DEVELOPMENT.md).
VENV_INTERNAL_DEPTH = 120
WINDOWS_MAX_PATH = 260


def choose_venv_dir(repo_root: Path, env: dict[str, str], is_windows: bool, long_paths: bool) -> Path:
    """Pick the virtualenv location: $DEVTRACE_VENV, else ./.venv, else a short per-user path."""
    if env.get("DEVTRACE_VENV"):
        return Path(env["DEVTRACE_VENV"]).expanduser()
    local = repo_root / ".venv"
    if is_windows and not long_paths and len(str(local)) + VENV_INTERNAL_DEPTH >= WINDOWS_MAX_PATH:
        return Path.home() / ".venvs" / repo_root.name
    return local


def resolve_data_dir(repo_root: Path, env: dict[str, str]) -> Path:
    """Dataset output folder; must be outside the repository (ADR-0002)."""
    raw = env.get("DEVTRACE_DATA_DIR")
    data_dir = Path(raw).expanduser() if raw else repo_root.parent / "engineering-data"
    data_dir = data_dir.resolve()
    if data_dir == repo_root.resolve() or repo_root.resolve() in data_dir.parents:
        raise ValueError(f"dataset output {data_dir} must be outside the repository (ADR-0002)")
    return data_dir


def ensure_env_file(repo_root: Path) -> bool:
    """Copy .env.example to .env if .env is missing. Returns True if a file was created."""
    target, example = repo_root / ".env", repo_root / ".env.example"
    if target.exists() or not example.exists():
        return False
    shutil.copyfile(example, target)
    return True


def windows_long_paths_enabled() -> bool:
    if sys.platform != "win32":
        return True
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
            return winreg.QueryValueEx(key, "LongPathsEnabled")[0] == 1
    except OSError:
        return False


def _run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def find_tool(name: str, is_windows: bool = sys.platform == "win32") -> str | None:
    """Locate an executable. On Windows prefer ``name.exe``: under Git Bash, ``shutil.which``
    can return an extensionless shell script (e.g. Docker Desktop's ``resources\\bin\\docker``),
    which CreateProcess cannot run (DEF-0001)."""
    if is_windows:
        found = shutil.which(name + ".exe")
        if found:
            return found
    return shutil.which(name)


def _first_line(cmd: list[str]) -> str:
    try:
        result = _run(cmd)
    except OSError as exc:
        return f"ERROR: {exc}"
    lines = (result.stdout or result.stderr).splitlines()
    return lines[0] if result.returncode == 0 and lines else f"ERROR: exit {result.returncode}"


def tool_report() -> list[tuple[str, str]]:
    rows = [("python", sys.version.split()[0])]
    for name in ("git", "gh", "node", "docker"):
        path = find_tool(name)
        rows.append((name, _first_line([path, "--version"]) if path else "NOT FOUND"))
    docker = find_tool("docker")
    if docker:
        daemon = _first_line([docker, "info", "--format", "{{.ServerVersion}}"])
        rows.append(("docker daemon", "NOT RUNNING" if daemon.startswith("ERROR") else daemon))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--no-venv", action="store_true", help="skip virtualenv creation")
    opts = parser.parse_args(argv)
    failures: list[str] = []

    for key, value in (("core.hooksPath", ".githooks"), ("core.longpaths", "true")):
        result = _run(["git", "config", key, value], cwd=REPO_ROOT)
        print(f"[git] {key}={value}" if result.returncode == 0 else f"[git] FAILED {key}: {result.stderr}")
        if result.returncode != 0:
            failures.append(f"git config {key}")

    if not opts.no_venv:
        venv = choose_venv_dir(
            REPO_ROOT, dict(os.environ), sys.platform == "win32", windows_long_paths_enabled()
        )
        py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        if not py.exists():
            print(f"[venv] creating {venv}")
            if _run([sys.executable, "-m", "venv", str(venv)]).returncode != 0:
                failures.append("venv create")
        if py.exists():
            pip = _run([str(py), "-m", "pip", "install", "-q", "-r", str(REPO_ROOT / "requirements-dev.txt")])
            print(f"[venv] {py} - dev requirements " + ("installed" if pip.returncode == 0 else "FAILED"))
            if pip.returncode != 0:
                print(pip.stderr, file=sys.stderr)
                failures.append("pip install")

    try:
        data_dir = resolve_data_dir(REPO_ROOT, dict(os.environ))
        for sub in DATA_SUBDIRS:
            (data_dir / sub).mkdir(parents=True, exist_ok=True)
        print(f"[data] dataset output folder: {data_dir}")
    except (ValueError, OSError) as exc:
        print(f"[data] FAILED: {exc}", file=sys.stderr)
        failures.append("data dir")

    print(
        "[env] created .env from .env.example"
        if ensure_env_file(REPO_ROOT)
        else "[env] .env present (unchanged)"
    )

    print("[tools]")
    for name, version in tool_report():
        print(f"  {name:14} {version}")

    if failures:
        print(f"Setup finished with failures: {', '.join(failures)}", file=sys.stderr)
        return 1
    print("Setup complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
