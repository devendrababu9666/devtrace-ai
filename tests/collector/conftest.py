"""Fixtures: throwaway git repositories with real commits, engineering inputs and JUnit reports.

Collector tests never touch the project's own repository or dataset folder.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from collector.sensitive import SensitiveScanner

CLAUDE = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites name="pytest tests"><testsuite name="pytest" errors="1" failures="1" skipped="1" tests="4"
 time="0.5" timestamp="2026-12-01T10:00:00.000000+05:30" hostname="buildhost-test">
<testcase classname="tests.unit.test_app" name="test_ok" time="0.01" />
<testcase classname="tests.unit.test_app" name="test_bad" time="0.02">
<failure message="assert 1 == 2">def test_bad():
&gt;       assert 1 == 2
E       assert 1 == 2

tests/unit/test_app.py:5: AssertionError</failure></testcase>
<testcase classname="tests.unit.test_app.TestGroup" name="test_err" time="0.03">
<error message="failed on setup with &quot;RuntimeError: boom&quot;" type="RuntimeError">RuntimeError: boom</error>
</testcase>
<testcase classname="tests.unit.test_app" name="test_skip" time="0.0"><skipped message="not on windows" /></testcase>
</testsuite></testsuites>
"""

REQ = """---
id: REQ-0001
type: requirement
title: Upload documents
area: application
priority: must
status: accepted
milestone: M3
source: test-brief
---
## Statement
Users can upload files.

## Acceptance criteria
- [ ] PDF accepted
- [x] TXT accepted
"""

TASK = """---
id: TASK-0001
type: task
title: Build upload
status: done
milestone: M3
requirements: [REQ-0001]
---
Build the upload endpoint.
"""

ADR = """---
id: ADR-0001
type: adr
title: Use files
status: accepted
date: 2026-12-01
deciders: [owner]
supersedes: null
---
## Context
Need storage.

## Decision
Use files.

## Consequences
Simple.
"""

DEFECT = """---
id: DEF-0001
type: defect
title: Upload crashes on empty file
status: verified
component: app
github_issue: null
discovered_at: 2026-12-01
introduced_in: null
evidence:
  - kind: log
    ref: reports/DEF-0001/repro.log
fix_commits: []
regression_tests:
  - tests/unit/test_app.py::test_ok
verification_run: reports/runs/r1/junit.xml
---
## Observed problem
ZeroDivisionError on empty upload.

## Reproduction steps
1. Upload an empty file.

## Investigation
Size was used as a divisor.

## Root cause
No empty-file guard.

## Fix
Guard added.

## Verification
test_ok passes.
"""


@dataclass
class Fixture:
    repo: Path
    data_dir: Path
    shas: dict[str, str]

    def git(self, *args: str) -> str:
        return run_git(self.repo, *args)


def run_git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def write(repo: Path, rel: str, content: str | bytes) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8", newline="\n")


def commit(repo: Path, message: str) -> str:
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", message)
    return run_git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def scanner() -> SensitiveScanner:
    return SensitiveScanner(hostname="buildhost-test", extra_terms=[])


@pytest.fixture
def project(tmp_path: Path) -> Fixture:
    """A small repo: root commit, rename + binary + delete, a feature branch merged with --no-ff."""
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "config", "user.name", "Owner Name")
    run_git(repo, "config", "user.email", "owner@realmail.test")
    run_git(repo, "config", "core.autocrlf", "false")
    write(repo, ".gitignore", "reports/\n")
    write(repo, "src/app.py", "def upload(data):\n    return len(data)\n")
    write(repo, "src/old_name.py", "VALUE = 1\n")
    write(repo, "README.md", "# Test project\n\nHello.\n")
    write(repo, "engineering-inputs/requirements/REQ-0001.md", REQ)
    write(repo, "engineering-inputs/tasks/TASK-0001.md", TASK)
    write(repo, "engineering-inputs/adr/ADR-0001-use-files.md", ADR)
    write(repo, "engineering-inputs/templates/task.md", "---\nid: TASK-nnnn\n---\nTemplate.\n")
    shas = {"root": commit(repo, f"Initial commit\n\nTask: TASK-0001\nRefs: REQ-0001, ADR-0001\n{CLAUDE}")}

    write(repo, "src/app.py", "def upload(data):\n    if not data:\n        return 0\n    return len(data)\n")
    (repo / "src/old_name.py").rename(repo / "src/new_name.py")
    write(repo, "assets/logo.bin", bytes(range(256)) * 4)
    write(repo, "engineering-inputs/defects/DEF-0001.md", DEFECT)
    shas["second"] = commit(repo, "Guard empty uploads\n\nDefect: DEF-0001\nFixes: #12")

    run_git(repo, "switch", "-q", "-c", "feature/x")
    (repo / "README.md").unlink()
    shas["feature"] = commit(repo, f"Remove README\n\nTask: TASK-0001\n{CLAUDE}")
    run_git(repo, "switch", "-q", "main")
    run_git(repo, "merge", "-q", "--no-ff", "-m", "Merge branch 'feature/x'", "feature/x")
    shas["merge"] = run_git(repo, "rev-parse", "HEAD").strip()

    write(repo, "reports/DEF-0001/repro.log", "Traceback ...\nZeroDivisionError: division by zero\n")
    write(repo, "reports/runs/r1/junit.xml", JUNIT)
    write(
        repo,
        "reports/runs/r1/meta.json",
        json.dumps(
            {
                "head_sha": shas["second"],
                "worktree_dirty": False,
                "command": "pytest",
                "exit_code": 1,
                "python_version": "3.12.0",
                "platform": "Test-1.0",
            }
        ),
    )
    return Fixture(repo=repo, data_dir=tmp_path / "engineering-data", shas=shas)
