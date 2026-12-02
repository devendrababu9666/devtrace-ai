"""Helpers shared by all collectors: time, hashing, git access, repository identity, record building."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from collector import SCHEMA_VERSION, __version__

TOOL = f"devtrace-collector/{__version__}"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


class CollectorError(Exception):
    """A collection step failed in a way the caller must report (never silently ignored)."""


# --- time -----------------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_utc(value: str | datetime) -> str:
    """Normalise an ISO-8601 timestamp (any offset) to ``YYYY-MM-DDTHH:MM:SSZ``.

    Naive timestamps are rejected rather than guessed.
    """
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {value!r}")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {value!r}")
    return dt


# --- filesystem -----------------------------------------------------------------------------

_WIN_LONG_PREFIX = "\\\\?\\"


def fs_path(path: Path, is_windows: bool = sys.platform == "win32") -> Path:
    """Path usable for file I/O even beyond Windows' 260-character MAX_PATH (DEF-0002).

    With LongPathsEnabled off, plain reads of files whose absolute path exceeds 260 characters
    fail with FileNotFoundError; the ``\\\\?\\`` extended-length prefix lifts the limit. Other
    platforms get the path unchanged.
    """
    if not is_windows:
        return path
    text = str(path)
    if text.startswith(_WIN_LONG_PREFIX):
        return path
    return Path(_WIN_LONG_PREFIX + os.path.abspath(text))


# --- hashing --------------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


# --- git ------------------------------------------------------------------------------------


def git(repo: Path, *args: str, check: bool = True) -> str:
    """Run a read-only git command in ``repo`` and return stdout (UTF-8, undecodable bytes replaced)."""
    result = subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=repo,
        capture_output=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise CollectorError(
            f"git {' '.join(args)} failed ({result.returncode}): {result.stderr.decode('utf-8', 'replace').strip()}"
        )
    return result.stdout.decode("utf-8", errors="replace")


def git_bytes(repo: Path, *args: str) -> bytes:
    result = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True)
    if result.returncode != 0:
        raise CollectorError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout


def repo_root(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel").strip())


def head_sha(repo: Path) -> str | None:
    out = git(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()
    return out if SHA_RE.match(out) else None


def worktree_dirty(repo: Path) -> bool:
    """True if tracked files are modified OR untracked (non-ignored) files exist.

    Untracked files count: new, uncommitted source code is exactly what a test run may be
    exercising (DEF-0003: ignoring them made a run on uncommitted code look like a clean commit).
    """
    return bool(git(repo, "status", "--porcelain", "--untracked-files=all").strip())


def worktree_changes_sha256(repo: Path) -> str:
    """Hash of tracked changes (``git diff HEAD``) plus every untracked, non-ignored file's content."""
    parts = [git(repo, "diff", "HEAD", "--no-color", "--no-ext-diff")]
    for rel in sorted(git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0")):
        if rel:
            parts.append(f"\0untracked:{rel}:{sha256_bytes(fs_path(repo / rel).read_bytes())}")
    return sha256_text("".join(parts))


# --- repository identity --------------------------------------------------------------------

_CREDENTIALS_IN_URL = re.compile(r"(https?://)[^/@]+@")


@dataclass(frozen=True)
class Repository:
    name: str
    remote: str | None
    visibility: str | None

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "remote": self.remote, "visibility": self.visibility}


def detect_repository(repo: Path) -> Repository:
    """Repository identity from git remote + docs/OWNERSHIP_MANIFEST.json (if present). Unknowns stay None."""
    remote = git(repo, "config", "--get", "remote.origin.url", check=False).strip() or None
    if remote:
        remote = _CREDENTIALS_IN_URL.sub(r"\1", remote)
        remote = re.sub(r"\.git$", "", remote)
    name, visibility = repo.name, None
    manifest = repo / "docs" / "OWNERSHIP_MANIFEST.json"
    if fs_path(manifest).exists():
        info = json.loads(fs_path(manifest).read_text(encoding="utf-8")).get("repository", {})
        name = info.get("name", name)
        visibility = info.get("visibility")
    return Repository(name=name, remote=remote, visibility=visibility)


# --- records --------------------------------------------------------------------------------


def record_id(record_type: str, native_key: str) -> str:
    return f"dt:{record_type}:{native_key}"


@dataclass
class RecordDraft:
    """A record as produced by a collector, before the pipeline adds links, redaction and collected_at."""

    record_type: str
    native_key: str
    created_at: str
    source: dict[str, Any]
    repository: dict[str, Any]
    payload: dict[str, Any]
    provenance: dict[str, Any]
    authorship: dict[str, Any]
    classification: str = "real_development"
    related_records: list[dict[str, str]] = field(default_factory=list)

    @property
    def record_id(self) -> str:
        return record_id(self.record_type, self.native_key)

    def to_record(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "record_type": self.record_type,
            "schema_version": SCHEMA_VERSION,
            "created_at": self.created_at,
            "collected_at": None,  # set by the store
            "source": self.source,
            "repository": self.repository,
            "related_records": list(self.related_records),
            "authorship": self.authorship,
            "provenance": self.provenance,
            "classification": self.classification,
            "redaction": {"status": "not_scanned", "scanner": None, "findings": []},
            "payload": self.payload,
        }


def link(target: str, relation: str, evidence: str) -> dict[str, str]:
    return {"record_id": target, "relation": relation, "evidence": evidence}


@dataclass
class CollectorResult:
    """What one collector produced; errors are reported by the pipeline, never dropped."""

    name: str
    records: list[RecordDraft] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped_known: int = 0
    notes: list[str] = field(default_factory=list)
