"""Warn (never block) when a commit message lacks traceability trailers.

See ADR-0004: links between commits and requirements/tasks/defects come only from
trailers written at commit time, so a reminder at commit time is the cheapest fix.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TRACE_TRAILERS = ("Refs", "Task", "Fixes", "Defect")
_TRAILER = re.compile(r"^(?P<key>[A-Za-z][A-Za-z-]*):\s*(?P<value>\S.*)$")
MAX_SUBJECT = 72


def parse_trailers(message: str) -> dict[str, list[str]]:
    """Return trailers from the last paragraph of ``message`` (comment lines ignored)."""
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    while lines and not lines[-1].strip():
        lines.pop()
    block: list[str] = []
    for line in reversed(lines):
        if not line.strip():
            break
        block.append(line)
    trailers: dict[str, list[str]] = {}
    for line in reversed(block):
        match = _TRAILER.match(line.strip())
        if match:
            trailers.setdefault(match["key"], []).append(match["value"].strip())
    return trailers


def check(message: str) -> list[str]:
    """Return human-readable warnings for ``message``."""
    content = [ln for ln in message.splitlines() if not ln.startswith("#")]
    subject = next((ln for ln in content if ln.strip()), "")
    if subject.startswith(("Merge ", "Revert ", "fixup! ", "squash! ")):
        return []
    warnings: list[str] = []
    if len(subject) > MAX_SUBJECT:
        warnings.append(f"subject is {len(subject)} characters (limit {MAX_SUBJECT})")
    trailers = parse_trailers(message)
    if not any(key in trailers for key in TRACE_TRAILERS):
        warnings.append(
            "no traceability trailer (" + ", ".join(f"{k}:" for k in TRACE_TRAILERS) + ") — "
            "add one if this commit implements a requirement, task or defect fix"
        )
    return warnings


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("usage: check_commit_msg.py <commit-msg-file>", file=sys.stderr)
        return 2
    message = Path(args[0]).read_text(encoding="utf-8", errors="replace")
    for warning in check(message):
        print(f"commit-msg warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
