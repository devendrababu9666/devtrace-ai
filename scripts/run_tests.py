"""Run pytest and keep the evidence the test collector needs.

    python scripts/run_tests.py [pytest args...]

Writes ``reports/runs/<UTC timestamp>/junit.xml`` and ``meta.json`` (commit SHA, whether the
working tree had uncommitted changes including untracked files, a hash of those changes, command,
exit code, Python and platform). Exits with pytest's exit code. Failed runs are kept: they are evidence too.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from collector.common import head_sha, worktree_changes_sha256, worktree_dirty  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    started = datetime.now(UTC)
    run_dir = REPO_ROOT / "reports" / "runs" / started.strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True, exist_ok=True)
    junit = run_dir / "junit.xml"

    dirty = worktree_dirty(REPO_ROOT)
    meta = {
        "head_sha": head_sha(REPO_ROOT),
        "worktree_dirty": dirty,
        "worktree_diff_sha256": worktree_changes_sha256(REPO_ROOT) if dirty else None,
        "trigger": "ci" if "CI" in os.environ else "local",
        "command": " ".join(["pytest", f"--junitxml={junit.relative_to(REPO_ROOT).as_posix()}", *args]),
        "python_version": platform.python_version(),
        "platform": platform.platform(terse=True),
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    exit_code = subprocess.call([sys.executable, "-m", "pytest", f"--junitxml={junit}", *args], cwd=REPO_ROOT)
    meta["exit_code"] = exit_code
    meta["finished_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"run_tests: report {junit.relative_to(REPO_ROOT)} (exit {exit_code}, dirty={dirty})")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
