"""Collect engineering-inputs/ (requirements, ADRs, tasks, defects, templates), repository docs, and
the local evidence files that defect records point to.

Identifiers come from each file's YAML front matter and are preserved as-is. Timestamps come from
git (first commit that added the file); files not yet committed are flagged, not hidden.
"""

from __future__ import annotations

import datetime as _dt
import os
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from collector.common import (
    TOOL,
    CollectorError,
    CollectorResult,
    RecordDraft,
    Repository,
    ai_coauthored_authorship,
    fs_path,
    git,
    link,
    record_id,
    sha256_bytes,
    to_utc,
)
from collector.git_collector import AI_COAUTHOR
from collector.test_collector import classname_to_nodeid, nodeid_record_id, parse_junit, run_native_key
from scripts.hooks.check_commit_msg import parse_trailers

INPUT_KINDS = {"requirements": "requirement", "adr": "adr", "tasks": "task", "defects": "defect"}
ID_PREFIX = {"requirement": "REQ", "adr": "ADR", "task": "TASK", "defect": "DEF"}
DOC_GLOBS = ("*.md", "docs/*.md", "docs/*.json", "engineering-inputs/README.md")
_SECTION = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_CHECKBOX = re.compile(r"^\s*-\s*(?:\[[ xX]\]\s*)?(.+?)\s*$")


class FrontMatterError(ValueError):
    pass


def split_front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        raise FrontMatterError("missing YAML front matter")
    parts = re.split(r"^---\s*$", text, maxsplit=2, flags=re.MULTILINE)
    if len(parts) < 3:
        raise FrontMatterError("unterminated YAML front matter")
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as exc:
        raise FrontMatterError(f"invalid YAML front matter: {exc}") from exc
    if not isinstance(meta, dict):
        raise FrontMatterError("front matter is not a mapping")
    return _stringify_dates(meta), parts[2]


def _stringify_dates(value: Any) -> Any:
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _stringify_dates(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_stringify_dates(v) for v in value]
    return value


def sections(body: str) -> dict[str, str]:
    """Map '## Heading' -> section text (stripped). Text before the first heading is under ''."""
    out: dict[str, str] = {}
    matches = list(_SECTION.finditer(body))
    out[""] = body[: matches[0].start()].strip() if matches else body.strip()
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        out[match.group(1).strip().lower()] = body[match.end() : end].strip()
    return out


def _list_items(text: str | None) -> list[str]:
    if not text:
        return []
    return [m.group(1) for line in text.splitlines() if (m := _CHECKBOX.match(line))]


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def _str_list(value: Any) -> list[str]:
    if value is None:
        return []
    return [str(v) for v in (value if isinstance(value, list) else [value])]


class _FileContext:
    """Git facts about one file: first-added time, latest commit, worktree state, authorship."""

    def __init__(self, repo: Path, rel: str, data_dir: Path) -> None:
        self.repo, self.rel = repo, rel
        self.path = repo / rel
        self.data = fs_path(self.path).read_bytes()
        status = git(repo, "status", "--porcelain", "--", rel).strip()
        added = git(repo, "log", "--diff-filter=A", "--format=%cI", "--", rel).split()
        self.source_commit = git(repo, "log", "-1", "--format=%H", "--", rel).strip() or None
        if status.startswith("??") or not self.source_commit:
            self.state = "uncommitted"
        elif status:
            self.state = "dirty"
        else:
            self.state = "committed"
        if added:
            self.created_at, self.created_basis = to_utc(added[-1]), "first git commit adding the file"
        else:
            mtime = _dt.datetime.fromtimestamp(fs_path(self.path).stat().st_mtime, _dt.UTC)
            self.created_at, self.created_basis = to_utc(mtime), "file modification time (file not committed)"
        if self.state == "committed":
            self.raw_ref = f"git:{self.source_commit}:{rel}"
        else:
            raw_dir = data_dir / "raw" / "files"
            fs_path(raw_dir).mkdir(parents=True, exist_ok=True)
            digest = sha256_bytes(self.data)
            target = raw_dir / f"{digest}{self.path.suffix}"
            if not fs_path(target).exists():
                shutil.copyfile(fs_path(self.path), fs_path(target))
            self.raw_ref = f"raw/files/{target.name}"

    @property
    def text(self) -> str:
        return self.data.decode("utf-8", errors="replace")

    def provenance(self, method: str) -> dict[str, Any]:
        return {
            "capture_method": f"{method}; created_at = {self.created_basis}",
            "raw_ref": self.raw_ref,
            "content_sha256": sha256_bytes(self.data),
            "source_commit": self.source_commit if self.state != "uncommitted" else None,
            "worktree_state": self.state,
        }

    def authorship(self, repository: Repository) -> dict[str, Any]:
        if self.state == "uncommitted" or not self.source_commit:
            return {"mode": "unknown", "actors": [], "basis": "file not committed"}
        message = git(self.repo, "show", "-s", "--format=%an%x00%B", self.source_commit)
        author, body = message.split("\0", 1)
        if any(AI_COAUTHOR.search(c) for c in parse_trailers(body).get("Co-Authored-By", [])):
            return ai_coauthored_authorship(repository, author, f"latest commit {self.source_commit[:12]}")
        return {"mode": "unknown", "actors": [author], "basis": "no AI co-author trailer on latest commit"}


# Untracked files may be cited as evidence only from these folders (local run artifacts).
EVIDENCE_DIRS = ("reports/",)


def evidence_path_problem(repo: Path, ref: str) -> str | None:
    """Why ``ref`` (a path from front matter) may not be read, or None if it may (DEF-0006).

    Allowed: a relative path that stays inside the repository (symlinks included) and is either
    tracked by git or inside an EVIDENCE_DIRS folder. Everything else, e.g. ``../x`` or a git-ignored
    ``.env``, is refused before any file is opened.
    """
    norm = ref.replace("\\", "/")
    if not norm or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return "absolute or empty path"
    if ".." in norm.split("/"):
        return "path leaves the repository"
    root = os.path.normcase(os.path.realpath(fs_path(repo)))
    target = os.path.normcase(os.path.realpath(fs_path(repo / norm)))
    if os.path.commonpath([root, target]) != root:
        return "path resolves outside the repository"
    if norm.startswith(EVIDENCE_DIRS):
        return None
    if git(repo, "ls-files", "--error-unmatch", "--", norm, check=False).strip():
        return None
    return f"not tracked by git and not under {', '.join(EVIDENCE_DIRS)}"


def collect_inputs(repo: Path, data_dir: Path, repository: Repository) -> CollectorResult:
    result = CollectorResult(name="engineering-inputs")
    base = repo / "engineering-inputs"
    if not base.exists():
        result.notes.append("engineering-inputs/ not found")
        return result
    for folder, rtype in INPUT_KINDS.items():
        for path in sorted((base / folder).glob("*.md")):
            rel = path.relative_to(repo).as_posix()
            try:
                result.records.extend(_input_records(repo, rel, rtype, data_dir, repository, result.notes))
            except (FrontMatterError, ValueError, KeyError, OSError, CollectorError) as exc:
                result.errors.append(f"{rel}: {exc}")
    return result


def _input_records(
    repo: Path, rel: str, rtype: str, data_dir: Path, repository: Repository, notes: list[str]
) -> list[RecordDraft]:
    ctx = _FileContext(repo, rel, data_dir)
    meta, body = split_front_matter(ctx.text)
    native = str(meta.get("id") or "")
    if not re.fullmatch(rf"{ID_PREFIX[rtype]}-\d{{4}}", native):
        raise ValueError(f"front matter id {native!r} is not a valid {ID_PREFIX[rtype]}-nnnn identifier")
    if not Path(rel).name.startswith(native):
        raise ValueError(f"file name does not start with its id {native}")
    sec = sections(body)
    title = str(meta.get("title") or "")
    common = dict(
        created_at=ctx.created_at,
        repository=repository.as_dict(),
        source={"system": "engineering-inputs", "native_id": native, "uri": rel, "tool": TOOL},
        provenance=ctx.provenance("YAML front matter + Markdown sections"),
        authorship=ctx.authorship(repository),
    )

    if rtype == "requirement":
        payload = {
            "id": native,
            "title": title,
            "area": _str_or_none(meta.get("area")),
            "priority": _str_or_none(meta.get("priority")),
            "status": _str_or_none(meta.get("status")),
            "milestone": _str_or_none(meta.get("milestone")),
            "source": _str_or_none(meta.get("source")),
            "statement": sec.get("statement") or None,
            "acceptance_criteria": _list_items(sec.get("acceptance criteria")),
            "path": rel,
        }
        return [RecordDraft(record_type=rtype, native_key=native, payload=payload, **common)]

    if rtype == "task":
        reqs = _str_list(meta.get("requirements"))
        payload = {
            "id": native,
            "title": title,
            "status": _str_or_none(meta.get("status")),
            "milestone": _str_or_none(meta.get("milestone")),
            "requirements": reqs,
            "description": sec.get("") or None,
            "path": rel,
        }
        related = [
            link(record_id("requirement", r), "implements_requirement", "front matter: requirements") for r in reqs
        ]
        return [RecordDraft(record_type=rtype, native_key=native, payload=payload, related_records=related, **common)]

    if rtype == "adr":
        supersedes = _str_or_none(meta.get("supersedes"))
        payload = {
            "id": native,
            "title": title,
            "status": _str_or_none(meta.get("status")),
            "date": _str_or_none(meta.get("date")),
            "deciders": _str_list(meta.get("deciders")),
            "supersedes": supersedes,
            "context": sec.get("context") or None,
            "decision": sec.get("decision") or None,
            "consequences": sec.get("consequences") or None,
            "path": rel,
        }
        related = [link(record_id("adr", supersedes), "supersedes", "front matter: supersedes")] if supersedes else []
        return [RecordDraft(record_type=rtype, native_key=native, payload=payload, related_records=related, **common)]

    # defect -> defect + bug_investigation + bug_resolution (one source file, three views)
    evidence = [
        {"kind": str(e.get("kind", "")), "ref": str(e.get("ref", ""))}
        for e in (meta.get("evidence") or [])
        if isinstance(e, dict)
    ]
    issue = meta.get("github_issue")
    defect_id = record_id("defect", native)
    evidence_links = []
    for ev in evidence:
        if evidence_path_problem(repo, ev["ref"]) is None and fs_path(repo / ev["ref"]).is_file():
            evidence_links.append(
                link(record_id("debug_log", ev["ref"]), "evidence", f"front matter evidence ({ev['kind']})")
            )
    defect = RecordDraft(
        record_type="defect",
        native_key=native,
        payload={
            "id": native,
            "title": title,
            "status": _str_or_none(meta.get("status")),
            "component": _str_or_none(meta.get("component")),
            "github_issue": issue if isinstance(issue, int) else None,
            "discovered_at": _str_or_none(meta.get("discovered_at")),
            "introduced_in": _str_or_none(meta.get("introduced_in")),
            "observed_problem": sec.get("observed problem") or None,
            "reproduction_steps": sec.get("reproduction steps") or None,
            "evidence": evidence,
            "path": rel,
        },
        related_records=evidence_links,
        **common,
    )
    investigation = RecordDraft(
        record_type="bug_investigation",
        native_key=native,
        payload={
            "defect_id": native,
            "investigation": sec.get("investigation") or None,
            "root_cause": sec.get("root cause") or None,
            "evidence_refs": [e["ref"] for e in evidence],
            "path": rel,
        },
        related_records=[link(defect_id, "investigates", "same defect file"), *evidence_links],
        **common,
    )

    verification_run = _str_or_none(meta.get("verification_run"))
    regression = _str_list(meta.get("regression_tests"))
    res_links = [link(defect_id, "resolves", "same defect file")]
    run_problem = evidence_path_problem(repo, verification_run) if verification_run else None
    if run_problem:
        raise ValueError(f"verification_run {verification_run!r} refused: {run_problem}")
    run_path = repo / verification_run if verification_run else None
    if run_path and fs_path(run_path).is_file():
        run_key = run_native_key(fs_path(run_path).read_bytes())
        res_links.append(link(record_id("test_run", run_key), "verified_by_run", "front matter: verification_run"))
        try:
            parsed = parse_junit(fs_path(run_path).read_bytes())
        except ValueError as exc:
            notes.append(f"{rel}: verification_run {verification_run} unreadable: {exc}")
            parsed = {"cases": []}
        in_run = {classname_to_nodeid(repo, c["classname"], c["name"])[0] for c in parsed["cases"]}
        for test in regression:
            if test in in_run:  # link only to executions that really exist in that run (DEF-0004)
                res_links.append(
                    link(nodeid_record_id(run_key, test), "regression_test", "front matter: regression_tests")
                )
            else:
                notes.append(f"{rel}: regression test {test} is not in verification run {verification_run}")
    elif verification_run:
        notes.append(f"{rel}: verification_run {verification_run} not found locally")
    resolution = RecordDraft(
        record_type="bug_resolution",
        native_key=native,
        payload={
            "defect_id": native,
            "status": _str_or_none(meta.get("status")),
            "fix_description": sec.get("fix") or None,
            "fix_commits_declared": _str_list(meta.get("fix_commits")),
            "regression_tests": regression,
            "verification_run": verification_run,
            "verification": sec.get("verification") or None,
            "path": rel,
        },
        related_records=res_links,
        **common,
    )
    return [defect, investigation, resolution]


def collect_evidence_logs(
    repo: Path, data_dir: Path, repository: Repository, defects: list[RecordDraft]
) -> CollectorResult:
    """debug_log records for local files that defect records cite as evidence (and that exist)."""
    result = CollectorResult(name="evidence-logs")
    cited: dict[str, list[str]] = {}
    for draft in defects:
        if draft.record_type != "defect":
            continue
        for ev in draft.payload["evidence"]:
            cited.setdefault(ev["ref"], []).append(draft.payload["id"])
    for ref, defect_ids in sorted(cited.items()):
        problem = evidence_path_problem(repo, ref)
        if problem:
            result.errors.append(f"evidence {ref!r} cited by {', '.join(defect_ids)} refused: {problem}")
            continue
        path = repo / ref
        if not fs_path(path).is_file():
            result.notes.append(f"evidence {ref} cited by {', '.join(defect_ids)} not found locally")
            continue
        try:
            ctx = _FileContext(repo, ref, data_dir)
            result.records.append(
                RecordDraft(
                    record_type="debug_log",
                    native_key=ref,
                    created_at=ctx.created_at,
                    source={"system": "local-file", "native_id": ref, "uri": ref, "tool": TOOL},
                    repository=repository.as_dict(),
                    payload={
                        "path": ref,
                        "bytes": len(ctx.data),
                        "content": ctx.text,
                        "referenced_by": defect_ids,
                    },
                    provenance=ctx.provenance("verbatim local file cited as defect evidence"),
                    authorship={"mode": "automated_local", "actors": [], "basis": "captured command output"},
                    related_records=[
                        link(record_id("defect", d), "evidence_for", "defect front matter") for d in defect_ids
                    ],
                )
            )
        except (OSError, CollectorError) as exc:
            result.errors.append(f"{ref}: {exc}")
    return result


def _doc_kind(rel: str) -> str:
    if rel.endswith("README.md"):
        return "readme"
    if rel == "docs/PLAN.md":
        return "plan"
    if rel.endswith(".json"):
        return "manifest"
    if rel.startswith("engineering-inputs/templates/"):
        return "template"
    return "project_doc"


def collect_documentation(repo: Path, data_dir: Path, repository: Repository) -> CollectorResult:
    result = CollectorResult(name="documentation")
    paths = {p for pattern in DOC_GLOBS for p in repo.glob(pattern)}
    paths |= set((repo / "engineering-inputs" / "templates").glob("*.md"))
    for path in sorted(paths):
        rel = path.relative_to(repo).as_posix()
        try:
            ctx = _FileContext(repo, rel, data_dir)
            text = ctx.text
            heading = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), None)
            kind = _doc_kind(rel)
            result.records.append(
                RecordDraft(
                    record_type="documentation",
                    native_key=rel,
                    created_at=ctx.created_at,
                    source={"system": "repository-docs", "native_id": rel, "uri": rel, "tool": TOOL},
                    repository=repository.as_dict(),
                    payload={
                        "path": rel,
                        "doc_kind": kind,
                        "title": heading,
                        "content": text,
                        "bytes": len(ctx.data),
                    },
                    provenance=ctx.provenance("verbatim file snapshot at latest commit"),
                    authorship=ctx.authorship(repository),
                    classification="template" if kind == "template" else "real_development",
                )
            )
        except (OSError, CollectorError) as exc:
            result.errors.append(f"{rel}: {exc}")
    return result
