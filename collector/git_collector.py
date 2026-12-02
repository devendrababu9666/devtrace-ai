"""Collect commits and per-file code changes from a git repository (read-only).

For every commit reachable from local branches, remote-tracking branches or tags:
* a ``commit`` record (metadata, trailers, explicit references, numstat totals, branches);
* for non-merge commits, one ``code_change`` record per changed file with the real diff.

Incremental: commits already in the store are re-read for metadata/branches only (branch
membership changes after merges); their diffs and raw files are not regenerated.
The repository is never modified: only ``git rev-list/show/diff-tree/for-each-ref`` are used.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from collector.common import (
    TOOL,
    CollectorError,
    CollectorResult,
    RecordDraft,
    Repository,
    fs_path,
    git,
    link,
    record_id,
    sha256_text,
    to_utc,
)
from scripts.hooks.check_commit_msg import parse_trailers

MAX_DIFF_BYTES = 200_000
REFERENCE_TRAILERS = ("Refs", "Task", "Fixes", "Defect", "Requirement")
_ID_PATTERNS = {
    "requirement_ids": re.compile(r"\bREQ-\d{4}\b"),
    "task_ids": re.compile(r"\bTASK-\d{4}\b"),
    "defect_ids": re.compile(r"\bDEF-\d{4}\b"),
    "adr_ids": re.compile(r"\bADR-\d{4}\b"),
}
_ISSUE = re.compile(r"(?<![\w/])#(\d+)\b")
_ID_TO_TYPE = {"requirement_ids": "requirement", "task_ids": "task", "defect_ids": "defect", "adr_ids": "adr"}
AI_COAUTHOR = re.compile(r"claude|noreply@anthropic\.com", re.IGNORECASE)

LANGUAGES = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".md": "markdown",
    ".json": "json",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".toml": "toml",
    ".sql": "sql",
    ".html": "html",
    ".css": "css",
    ".sh": "shell",
    ".txt": "text",
    ".xml": "xml",
    ".ini": "ini",
}
_STATUS = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "C": "copied", "T": "type_changed"}


def language_for(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if name in {"Dockerfile", "LICENSE"} or name.startswith(".env"):
        return {"Dockerfile": "dockerfile", "LICENSE": "text"}.get(name, "dotenv")
    if path.startswith(".githooks/"):
        return "shell"
    return LANGUAGES.get(Path(name).suffix.lower())


def extract_references(trailers: dict[str, list[str]]) -> dict[str, list]:
    refs: dict[str, list] = {key: [] for key in _ID_PATTERNS}
    issues: list[int] = []
    for key in REFERENCE_TRAILERS:
        for value in trailers.get(key, []):
            for field, pattern in _ID_PATTERNS.items():
                refs[field].extend(m for m in pattern.findall(value) if m not in refs[field])
            issues.extend(int(n) for n in _ISSUE.findall(value) if int(n) not in issues)
    return {**{k: sorted(v) for k, v in refs.items()}, "issue_numbers": sorted(issues)}


def _branch_membership(repo: Path) -> dict[str, list[str]]:
    refs = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes").split()
    membership: dict[str, set[str]] = {}
    for ref in refs:
        if ref.endswith("/HEAD") or "/" not in ref and ref == "origin":
            continue
        for sha in git(repo, "rev-list", ref).split():
            membership.setdefault(sha, set()).add(ref)
    return {sha: sorted(names) for sha, names in membership.items()}


def _parse_numstat_z(raw: str) -> list[tuple[int | None, int | None, str, str | None]]:
    """Return (additions, deletions, path, old_path) from ``--numstat -z`` output."""
    tokens = raw.split("\0")
    out, i = [], 0
    while i < len(tokens):
        head = tokens[i]
        if not head:
            i += 1
            continue
        added, deleted, path = head.split("\t", 2)
        old_path = None
        if path == "":  # rename/copy: old and new path follow as separate tokens
            old_path, path = tokens[i + 1], tokens[i + 2]
            i += 3
        else:
            i += 1
        out.append((None if added == "-" else int(added), None if deleted == "-" else int(deleted), path, old_path))
    return out


def _parse_name_status_z(raw: str) -> dict[str, str]:
    tokens = [t for t in raw.split("\0")]
    status: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        code = tokens[i]
        if not code:
            i += 1
            continue
        kind = _STATUS.get(code[0], "unknown")
        if code[0] in "RC":
            status[tokens[i + 2]] = kind
            i += 3
        else:
            status[tokens[i + 1]] = kind
            i += 2
    return status


def _split_patch(patch: str) -> dict[str, str]:
    """Split a multi-file patch into {new_path: file_patch}."""
    chunks: dict[str, str] = {}
    current: list[str] = []

    def flush() -> None:
        if not current:
            return
        path = None
        for line in current:
            if line.startswith("+++ b/"):
                path = line[6:]
                break
            if line.startswith("rename to ") or line.startswith("copy to "):
                path = line.split(" to ", 1)[1]
        if path is None:
            for line in current:
                if line.startswith("--- a/"):
                    path = line[6:]
                    break
        if path is None:  # e.g. binary or mode-only change: take b/ path from header
            header = current[0]
            path = header.split(" b/", 1)[1] if " b/" in header else header
        chunks[path] = "\n".join(current) + "\n"

    for line in patch.splitlines():
        if line.startswith("diff --git "):
            flush()
            current = [line]
        elif current:
            current.append(line)
    flush()
    return chunks


def _commit_meta(repo: Path, sha: str) -> dict:
    raw = git(repo, "show", "-s", "--format=%H%x00%P%x00%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI%x00%B", sha)
    fields = raw.split("\0", 8)
    if len(fields) != 9:
        raise CollectorError(f"unexpected git show output for {sha}")
    full, parents, an, ae, ad, cn, ce, cd, body = fields
    return {
        "sha": full,
        "parents": parents.split(),
        "author_name": an,
        "author_email": ae,
        "author_date": ad,
        "committer_name": cn,
        "committer_email": ce,
        "committer_date": cd,
        "message": body.rstrip("\n") + "\n",
        "raw_header": raw,
    }


def collect_git(
    repo: Path, data_dir: Path, repository: Repository, known_commit_ids: set[str] | None = None
) -> CollectorResult:
    result = CollectorResult(name="git")
    known = known_commit_ids or set()
    try:
        shas = git(repo, "rev-list", "--reverse", "--date-order", "--branches", "--remotes", "--tags").split()
        branches = _branch_membership(repo)
    except CollectorError as exc:
        result.errors.append(str(exc))
        return result

    raw_dir = data_dir / "raw" / "git"
    for sha in shas:
        try:
            is_known = record_id("commit", sha) in known
            result.records.extend(_collect_commit(repo, sha, branches.get(sha, []), repository, raw_dir, is_known))
            if is_known:
                result.skipped_known += 1
        except (CollectorError, ValueError, IndexError) as exc:
            result.errors.append(f"commit {sha}: {exc}")
    return result


def _collect_commit(
    repo: Path, sha: str, branches: list[str], repository: Repository, raw_dir: Path, is_known: bool
) -> list[RecordDraft]:
    meta = _commit_meta(repo, sha)
    parents = meta["parents"]
    is_merge = len(parents) > 1
    base_args = [parents[0], sha] if is_merge else ["--root", sha]
    numstat_raw = git(repo, "diff-tree", "-r", "-M", "--no-commit-id", "-z", "--numstat", *base_args)
    status_raw = git(repo, "diff-tree", "-r", "-M", "--no-commit-id", "-z", "--name-status", *base_args)
    numstat = _parse_numstat_z(numstat_raw)
    statuses = _parse_name_status_z(status_raw)

    trailers = parse_trailers(meta["message"])
    references = extract_references(trailers)
    coauthors = trailers.get("Co-Authored-By", [])
    if any(AI_COAUTHOR.search(c) for c in coauthors):
        authorship = {
            "mode": "human_with_ai",
            "actors": [meta["author_name"], "claude-code"],
            "basis": "Co-Authored-By trailer names the AI agent; commit author is the human owner",
        }
    else:
        authorship = {
            "mode": "unknown",
            "actors": [meta["author_name"]],
            "basis": "no AI co-author trailer; authorship not otherwise recorded",
        }

    related = [link(record_id("commit", p), "child_of", "git parent") for p in parents]
    for field, rtype in _ID_TO_TYPE.items():
        for ref in references[field]:
            related.append(link(record_id(rtype, ref), f"references_{rtype}", "commit trailer"))

    subject = meta["message"].splitlines()[0] if meta["message"].strip() else ""
    payload = {
        "sha": sha,
        "parents": parents,
        "author": {"name": meta["author_name"], "email_sha256": sha256_text(meta["author_email"].lower())},
        "committer": {
            "name": meta["committer_name"],
            "email_sha256": sha256_text(meta["committer_email"].lower()),
        },
        "authored_at_original": meta["author_date"],
        "committed_at_original": meta["committer_date"],
        "subject": subject,
        "message": meta["message"],
        "trailers": trailers,
        "references": references,
        "branches": branches,
        "is_merge": is_merge,
        "diff_base": parents[0] if is_merge else None,
        "files_changed": len(numstat),
        "additions": sum(a or 0 for a, _, _, _ in numstat),
        "deletions": sum(d or 0 for _, d, _, _ in numstat),
        "binary_files": sum(1 for a, d, _, _ in numstat if a is None and d is None),
    }
    raw_ref = f"raw/git/{sha}.json"
    source = {"system": "git", "native_id": sha, "uri": None, "tool": TOOL}
    commit_draft = RecordDraft(
        record_type="commit",
        native_key=sha,
        created_at=to_utc(meta["committer_date"]),
        source=source,
        repository=repository.as_dict(),
        payload=payload,
        provenance={
            "capture_method": "git show -s; git diff-tree --numstat/--name-status",
            "raw_ref": raw_ref,
            "content_sha256": sha256_text(meta["raw_header"] + numstat_raw + status_raw),
            "source_commit": sha,
            "worktree_state": "committed",
        },
        authorship=authorship,
        related_records=related,
    )
    drafts = [commit_draft]
    if is_known:
        return drafts

    patch = (
        ""
        if is_merge
        else git(
            repo,
            "diff-tree",
            "-p",
            "-M",
            "--root",
            "--no-color",
            "--no-ext-diff",
            "--no-commit-id",
            "--full-index",
            sha,
        )
    )
    fs_path(raw_dir).mkdir(parents=True, exist_ok=True)
    fs_path(raw_dir / f"{sha}.json").write_text(
        json.dumps(
            {
                "sha": sha,
                "show_header": meta["raw_header"],
                "numstat_z": numstat_raw,
                "name_status_z": status_raw,
                "patch": patch,
                "branches_at_first_collection": branches,
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
        newline="\n",
    )

    if is_merge:  # merged content is already captured by the merged commits' own code changes
        return drafts

    file_patches = _split_patch(patch)
    for additions, deletions, path, old_path in numstat:
        diff = file_patches.get(path)
        is_binary = additions is None and deletions is None
        diff_bytes = len(diff.encode("utf-8")) if diff else 0
        truncated = diff_bytes > MAX_DIFF_BYTES
        if truncated:
            diff = diff.encode("utf-8")[:MAX_DIFF_BYTES].decode("utf-8", "ignore")
        drafts.append(
            RecordDraft(
                record_type="code_change",
                native_key=f"{sha}:{path}",
                created_at=commit_draft.created_at,
                source={"system": "git", "native_id": f"{sha}:{path}", "uri": None, "tool": TOOL},
                repository=repository.as_dict(),
                payload={
                    "commit_sha": sha,
                    "path": path,
                    "old_path": old_path,
                    "change_type": statuses.get(path, "unknown"),
                    "additions": additions,
                    "deletions": deletions,
                    "is_binary": is_binary,
                    "language": language_for(path),
                    "diff": None if is_binary else diff,
                    "diff_bytes": diff_bytes,
                    "diff_truncated": truncated,
                },
                provenance={
                    "capture_method": "git diff-tree -p -M --root",
                    "raw_ref": raw_ref,
                    "content_sha256": sha256_text(diff or f"binary:{path}"),
                    "source_commit": sha,
                    "worktree_state": "committed",
                },
                authorship=authorship,
                related_records=[link(commit_draft.record_id, "part_of_commit", "git diff-tree")],
            )
        )
    return drafts
