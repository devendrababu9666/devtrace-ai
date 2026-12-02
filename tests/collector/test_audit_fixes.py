"""Regression tests for the defects found by the M1 audit (DEF-0005 .. DEF-0009)."""

import json
import os
import time
from pathlib import Path

import pytest

from collector.common import CollectorError, detect_repository
from collector.inputs_collector import evidence_path_problem
from collector.pipeline import run_collection
from collector.validator import validate

from .conftest import Fixture, commit, write


@pytest.fixture
def collected(project: Fixture, scanner) -> Fixture:
    write(project.repo, "tests/unit/test_app.py", "def test_ok(): pass\n")
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert outcome.run_log["errors"] == []
    assert outcome.validation["status"] == "PASS", outcome.validation["errors"]
    return project


def _jsonl(data_dir: Path, rtype: str) -> list[dict]:
    path = data_dir / "normalized" / f"{rtype}.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _set_defect_front_matter(repo: Path, old: str, new: str) -> None:
    path = repo / "engineering-inputs/defects/DEF-0001.md"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


# --- DEF-0005: damaged dataset files are never silently rewritten ----------------------------


@pytest.mark.parametrize("damage", ["corrupt", "duplicate"])
def test_damaged_dataset_stops_collection_and_is_left_untouched(collected: Fixture, scanner, damage: str) -> None:
    path = collected.data_dir / "normalized" / "requirement.jsonl"
    good = path.read_text(encoding="utf-8")
    damaged = "{not json\n" + good if damage == "corrupt" else good + good
    path.write_text(damaged, encoding="utf-8", newline="\n")
    with pytest.raises(CollectorError, match="nothing was collected or written"):
        run_collection(collected.repo, collected.data_dir, scanner=scanner)
    assert path.read_text(encoding="utf-8") == damaged  # the evidence of damage is still there


def test_damaged_dataset_makes_cli_exit_2(collected: Fixture) -> None:
    from collector.cli import run_all

    path = collected.data_dir / "normalized" / "task.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8", newline="\n")
    assert run_all(["--repo", str(collected.repo), "--data-dir", str(collected.data_dir)]) == 2


# --- DEF-0006: evidence paths are confined to the repository ---------------------------------


@pytest.mark.parametrize(
    ("ref", "allowed"),
    [
        ("reports/DEF-0001/repro.log", True),  # untracked, but in the evidence folder
        ("src/app.py", True),  # tracked by git
        ("../outside.log", False),
        ("reports/../../outside.log", False),
        ("/etc/passwd", False),
        ("C:/Windows/win.ini", False),
        ("", False),
        ("secrets.txt", False),  # untracked and not under reports/
    ],
)
def test_evidence_path_rules(project: Fixture, ref: str, allowed: bool) -> None:
    write(project.repo, "secrets.txt", "x\n")
    assert (evidence_path_problem(project.repo, ref) is None) is allowed


def test_evidence_outside_repository_is_refused_and_other_records_are_kept(project: Fixture, scanner) -> None:
    outside = project.repo.parent / "outside.log"
    outside.write_text("must not be read\n", encoding="utf-8")
    _set_defect_front_matter(
        project.repo,
        "    ref: reports/DEF-0001/repro.log",
        "    ref: reports/DEF-0001/repro.log\n  - kind: log\n    ref: ../outside.log",
    )
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert any("'../outside.log'" in e and "refused" in e for e in outcome.run_log["errors"])
    assert outcome.exit_code == 1
    logs = {r["payload"]["path"]: r for r in _jsonl(project.data_dir, "debug_log")}
    assert set(logs) == {"reports/DEF-0001/repro.log"}  # the allowed evidence is still collected
    assert _jsonl(project.data_dir, "requirement") and _jsonl(project.data_dir, "commit")
    assert "must not be read" not in "".join(
        p.read_text(encoding="utf-8", errors="replace") for p in project.data_dir.rglob("*") if p.is_file()
    )


def test_git_ignored_file_outside_evidence_folder_is_refused(project: Fixture, scanner) -> None:
    write(project.repo, ".env", "API_TOKEN=not-a-real-token\n")
    write(project.repo, ".gitignore", "reports/\n.env\n")
    _set_defect_front_matter(project.repo, "ref: reports/DEF-0001/repro.log", "ref: .env")
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert any("'.env'" in e and "not tracked by git" in e for e in outcome.run_log["errors"])
    assert _jsonl(project.data_dir, "debug_log") == []
    defect = _jsonl(project.data_dir, "defect")[0]
    assert not [r for r in defect["related_records"] if r["relation"] == "evidence"]


def test_verification_run_outside_repository_is_an_error(project: Fixture, scanner) -> None:
    _set_defect_front_matter(project.repo, "verification_run: reports/runs/r1/junit.xml", "verification_run: ../x.xml")
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert any("verification_run '../x.xml' refused" in e for e in outcome.run_log["errors"])
    assert _jsonl(project.data_dir, "requirement")  # other input files are still collected


# --- DEF-0007: stale records are reported, not silently kept or deleted ------------------------


def test_record_whose_source_file_was_deleted_is_reported_stale(collected: Fixture) -> None:
    collected.git("rm", "-q", "engineering-inputs/tasks/TASK-0001.md")
    commit(collected.repo, "Remove TASK-0001")
    report = validate(collected.data_dir, collected.repo)
    stale = [w for w in report["warnings"] if w["check"] == "stale_record"]
    assert [w["record_id"] for w in stale] == ["dt:task:TASK-0001"]
    assert report["status"] == "PASS"  # a warning: the owner decides whether to remove it
    assert any(r["record_id"] == "dt:task:TASK-0001" for r in _jsonl(collected.data_dir, "task"))


def test_commit_no_longer_reachable_is_reported_stale(project: Fixture, scanner) -> None:
    project.git("switch", "-q", "-c", "throwaway")
    write(project.repo, "src/tmp.py", "X = 1\n")
    sha = commit(project.repo, "Temporary work")
    project.git("switch", "-q", "main")
    write(project.repo, "tests/unit/test_app.py", "def test_ok(): pass\n")
    run_collection(project.repo, project.data_dir, scanner=scanner)
    project.git("branch", "-q", "-D", "throwaway")
    report = validate(project.data_dir, project.repo)
    stale = {w["record_id"] for w in report["warnings"] if w["check"] == "stale_record"}
    assert stale == {f"dt:commit:{sha}", f"dt:code_change:{sha}:src/tmp.py"}


def test_nothing_is_stale_after_a_normal_run(collected: Fixture) -> None:
    report = validate(collected.data_dir, collected.repo)
    assert [w for w in report["warnings"] if w["check"] == "stale_record"] == []


# --- DEF-0008: collection does not write to the repository's .git/index -----------------------


def test_collection_does_not_rewrite_git_index(project: Fixture, scanner) -> None:
    index = project.repo / ".git" / "index"
    target = project.repo / "engineering-inputs/requirements/REQ-0001.md"
    time.sleep(1.1)
    os.utime(target, None)  # stale stat cache: plain `git status` would rewrite the index
    before = (index.stat().st_mtime_ns, index.read_bytes())
    run_collection(project.repo, project.data_dir, scanner=scanner)
    assert (index.stat().st_mtime_ns, index.read_bytes()) == before


# --- DEF-0009: authorship follows the owner's declaration, never assumes a human co-author ----


def _manifest(repo: Path, policy: dict | None) -> None:
    data = {"repository": {"name": "owner/project", "visibility": "private"}}
    if policy is not None:
        data["authorship_policy"] = policy
    write(repo, "docs/OWNERSHIP_MANIFEST.json", json.dumps(data))


def test_declared_ai_agent_policy_labels_ai_coauthored_work_as_ai_agent(project: Fixture, scanner) -> None:
    _manifest(project.repo, {"ai_coauthored_work": "ai_agent"})
    run_collection(project.repo, project.data_dir, scanner=scanner)
    commits = {r["payload"]["sha"]: r["authorship"] for r in _jsonl(project.data_dir, "commit")}
    root = commits[project.shas["root"]]
    assert root["mode"] == "ai_agent"
    assert root["actors"] == ["claude-code"]
    assert "Owner Name" in root["basis"] and "authorship_policy" in root["basis"]
    assert commits[project.shas["second"]]["mode"] == "unknown"  # no AI trailer: nothing is assumed
    req = _jsonl(project.data_dir, "requirement")[0]
    assert req["authorship"]["mode"] == "ai_agent"  # last changed by the root commit (AI trailer)


def test_without_policy_ai_coauthored_work_stays_human_with_ai(project: Fixture, scanner) -> None:
    _manifest(project.repo, None)
    run_collection(project.repo, project.data_dir, scanner=scanner)
    root = next(r for r in _jsonl(project.data_dir, "commit") if r["payload"]["sha"] == project.shas["root"])
    assert root["authorship"]["mode"] == "human_with_ai"
    assert "has not declared an authorship_policy" in root["authorship"]["basis"]


def test_invalid_authorship_policy_is_rejected(project: Fixture) -> None:
    _manifest(project.repo, {"ai_coauthored_work": "human"})
    with pytest.raises(CollectorError, match="authorship_policy"):
        detect_repository(project.repo)


def test_policy_change_reaches_code_changes_of_already_collected_commits(project: Fixture, scanner) -> None:
    _manifest(project.repo, None)
    run_collection(project.repo, project.data_dir, scanner=scanner)
    _manifest(project.repo, {"ai_coauthored_work": "ai_agent"})
    run_collection(project.repo, project.data_dir, scanner=scanner)
    commits = {r["payload"]["sha"]: r["authorship"] for r in _jsonl(project.data_dir, "commit")}
    changes = _jsonl(project.data_dir, "code_change")
    assert changes
    for change in changes:
        assert change["authorship"] == commits[change["payload"]["commit_sha"]], change["record_id"]
    root_changes = [c for c in changes if c["payload"]["commit_sha"] == project.shas["root"]]
    assert root_changes and all(c["authorship"]["mode"] == "ai_agent" for c in root_changes)
