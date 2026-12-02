"""Block commits whose staged changes add likely credentials.

Used by .githooks/pre-commit and by CI (``--diff-range`` mode). Only *added* lines are
scanned, so removing a leaked value is never blocked.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass

PATTERNS: dict[str, re.Pattern[str]] = {
    "anthropic_api_key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "openai_api_key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{20,}"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    "aws_access_key_id": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private_key_block": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    "password_assignment": re.compile(
        r"(?i)\b(?:password|passwd|secret|api_key|apikey|access_token)\b\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"
    ),
}


@dataclass(frozen=True)
class Finding:
    path: str
    line_no: int | None
    kind: str

    def __str__(self) -> str:
        where = f"{self.path}:{self.line_no}" if self.line_no else self.path
        return f"{where}: possible {self.kind}"


def scan_text(text: str) -> list[str]:
    """Return the kinds of secrets found in ``text``."""
    return [kind for kind, pattern in PATTERNS.items() if pattern.search(text)]


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def scan_diff(diff: str) -> list[Finding]:
    """Scan a unified diff (``git diff -U0``) and report secrets on added lines."""
    findings: list[Finding] = []
    path = "?"
    line_no: int | None = None
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:]
            path = target[2:] if target.startswith("b/") else target
            continue
        hunk = _HUNK.match(raw)
        if hunk:
            line_no = int(hunk.group(1))
            continue
        if raw.startswith("+"):
            for kind in scan_text(raw[1:]):
                findings.append(Finding(path, line_no, kind))
            if line_no is not None:
                line_no += 1
    return findings


def _git_diff(args: list[str]) -> str:
    result = subprocess.run(
        ["git", "diff", "--no-color", "-U0", "--no-ext-diff", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return result.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diff-range", help="scan `git diff <range>` instead of staged changes (CI)")
    opts = parser.parse_args(argv)

    diff = _git_diff([opts.diff_range] if opts.diff_range else ["--cached"])
    findings = scan_diff(diff)
    if not findings:
        return 0
    print("Secret scan blocked this change. Remove the value(s) and use .env instead:", file=sys.stderr)
    for finding in findings:
        print(f"  {finding}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
