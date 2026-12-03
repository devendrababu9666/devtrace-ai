from pathlib import Path

import pytest

from collector.common import Repository, record_id, sha256_text
from collector.git_collector import (
    _parse_numstat_z,
    collect_git,
    extract_references,
    language_for,
)

from .conftest import Fixture, commit, run_git, write

REPO = Repository(name="test/repo", remote=None, visibility=None)


def _by_type(result, rtype):
    return [d for d in result.records if d.record_type == rtype]


def _commit(result, sha):
    return next(d for d in _by_type(result, "commit") if d.native_key == sha)


def test_collects_every_commit_with_original_metadata(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    assert result.errors == []
    assert {d.native_key for d in _by_type(result, "commit")} == set(project.shas.values())
    root = _commit(result, project.shas["root"])
    assert root.payload["parents"] == []
    assert root.payload["author"]["name"] == "Owner Name"
    assert (
        root.payload["authored_at_original"] == project.git("show", "-s", "--format=%aI", project.shas["root"]).strip()
    )
    assert root.created_at.endswith("Z")
    assert root.payload["subject"] == "Initial commit"
    assert root.provenance["source_commit"] == project.shas["root"]


def test_author_email_is_hashed_not_stored(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    root = _commit(result, project.shas["root"])
    assert root.payload["author"]["email_sha256"] == sha256_text("owner@realmail.test")
    assert "owner@realmail.test" not in str(root.to_record())


def test_trailer_references_and_links(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    root = _commit(result, project.shas["root"])
    assert root.payload["references"]["task_ids"] == ["TASK-0001"]
    assert root.payload["references"]["requirement_ids"] == ["REQ-0001"]
    assert root.payload["references"]["adr_ids"] == ["ADR-0001"]
    second = _commit(result, project.shas["second"])
    assert second.payload["references"]["defect_ids"] == ["DEF-0001"]
    assert second.payload["references"]["issue_numbers"] == [12]
    targets = {(r["record_id"], r["relation"]) for r in root.related_records}
    assert (record_id("task", "TASK-0001"), "references_task") in targets
    assert (record_id("requirement", "REQ-0001"), "references_requirement") in targets


def test_authorship_from_coauthor_trailer_only(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    assert _commit(result, project.shas["root"]).authorship["mode"] == "human_with_ai"
    assert _commit(result, project.shas["second"]).authorship["mode"] == "unknown"


def test_code_changes_match_git_numstat(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    sha = project.shas["second"]
    changes = {d.payload["path"]: d.payload for d in _by_type(result, "code_change") if d.payload["commit_sha"] == sha}
    numstat = project.git("show", "--numstat", "-M", "--format=", sha).strip().splitlines()
    assert len(changes) == len(numstat) == 4
    for line in numstat:  # every count agrees with git's own numstat
        added, deleted, path = line.split("\t", 2)
        path = path.split(" => ")[-1].replace("{", "").replace("}", "")
        path = "src/new_name.py" if "new_name" in path else path
        expected = (None, None) if added == "-" else (int(added), int(deleted))
        assert (changes[path]["additions"], changes[path]["deletions"]) == expected, line
    app = changes["src/app.py"]
    assert (app["additions"], app["deletions"], app["change_type"]) == (2, 0, "modified")
    assert "+    if not data:" in app["diff"]
    assert app["language"] == "python"
    renamed = changes["src/new_name.py"]
    assert (renamed["change_type"], renamed["old_path"]) == ("renamed", "src/old_name.py")
    binary = changes["assets/logo.bin"]
    assert binary["is_binary"] and binary["diff"] is None and binary["additions"] is None
    commit_rec = _commit(result, sha).payload
    assert (commit_rec["files_changed"], commit_rec["binary_files"]) == (4, 1)
    assert commit_rec["additions"] == sum(c["additions"] or 0 for c in changes.values())


def test_deleted_file_and_root_commit_changes(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    feature = [d.payload for d in _by_type(result, "code_change") if d.payload["commit_sha"] == project.shas["feature"]]
    assert [(c["path"], c["change_type"], c["deletions"]) for c in feature] == [("README.md", "deleted", 3)]
    root = [d for d in _by_type(result, "code_change") if d.payload["commit_sha"] == project.shas["root"]]
    assert all(d.payload["change_type"] == "added" for d in root) and len(root) == 8


def test_merge_commit_and_branch_membership(project: Fixture) -> None:
    result = collect_git(project.repo, project.data_dir, REPO)
    merge = _commit(result, project.shas["merge"])
    assert merge.payload["is_merge"] is True
    assert merge.payload["diff_base"] == project.shas["second"]
    assert not [d for d in _by_type(result, "code_change") if d.payload["commit_sha"] == project.shas["merge"]]
    assert _commit(result, project.shas["feature"]).payload["branches"] == ["feature/x", "main"]
    assert _commit(result, project.shas["merge"]).payload["branches"] == ["main"]


def test_raw_git_output_is_preserved(project: Fixture) -> None:
    collect_git(project.repo, project.data_dir, REPO)
    raw = (project.data_dir / "raw" / "git" / f"{project.shas['second']}.json").read_text(encoding="utf-8")
    assert "owner@realmail.test" in raw  # verbatim original kept locally in raw/, never in normalized records
    assert "Guard empty uploads" in raw


def test_incremental_collection_skips_known_diffs(project: Fixture) -> None:
    first = collect_git(project.repo, project.data_dir, REPO)
    known = {d.record_id for d in _by_type(first, "commit")}
    second = collect_git(project.repo, project.data_dir, REPO, known)
    assert second.skipped_known == len(known)
    assert _by_type(second, "code_change") == []
    write(project.repo, "src/extra.py", "X = 2\n")
    new_sha = commit(project.repo, "Add extra\n\nTask: TASK-0001")
    third = collect_git(project.repo, project.data_dir, REPO, known)
    assert [d.payload["commit_sha"] for d in _by_type(third, "code_change")] == [new_sha]


def test_collection_never_modifies_the_repository(project: Fixture) -> None:
    def snapshot():
        return (
            project.git("for-each-ref"),
            project.git("status", "--porcelain", "--ignored"),
            project.git("rev-parse", "HEAD"),
            project.git("stash", "list"),
        )

    before = snapshot()
    collect_git(project.repo, project.data_dir, REPO)
    assert snapshot() == before


def test_errors_are_reported_not_raised(tmp_path: Path) -> None:
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    result = collect_git(not_a_repo, tmp_path / "out", REPO)
    assert result.records == [] and len(result.errors) == 1 and "git" in result.errors[0]


def test_empty_repository_yields_nothing(tmp_path: Path) -> None:
    run_git(tmp_path, "init", "-q")
    result = collect_git(tmp_path, tmp_path / "out", REPO)
    assert result.records == [] and result.errors == []


def test_extract_references_uses_only_reference_trailers() -> None:
    refs = extract_references(
        {"Refs": ["REQ-0001, ADR-0002"], "Task": ["TASK-0003"], "Fixes": ["#7"], "Reviewed-by": ["REQ-0009"]}
    )
    assert refs == {
        "requirement_ids": ["REQ-0001"],
        "task_ids": ["TASK-0003"],
        "defect_ids": [],
        "adr_ids": ["ADR-0002"],
        "issue_numbers": [7],
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("3\t1\tsrc/a.py\0", [(3, 1, "src/a.py", None)]),
        ("-\t-\timg.png\0", [(None, None, "img.png", None)]),
        ("0\t0\t\0old.py\0new.py\0", [(0, 0, "new.py", "old.py")]),
    ],
)
def test_parse_numstat_z(raw: str, expected) -> None:
    assert _parse_numstat_z(raw) == expected


@pytest.mark.parametrize(
    ("path", "lang"),
    [
        ("a/b.py", "python"),
        ("x.tsx", "typescript"),
        (".env.example", "dotenv"),
        (".githooks/pre-commit", "shell"),
        ("blob.bin", None),
    ],
)
def test_language_for(path: str, lang: str | None) -> None:
    assert language_for(path) == lang
