"""End-to-end: collect_all pipeline, incremental runs, reports, and every validator check."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from collector.pipeline import run_collection
from collector.validator import load_validators, validate

from .conftest import Fixture, commit, write

ROOT = Path(__file__).resolve().parents[2]


def _jsonl(data_dir: Path, rtype: str) -> list[dict]:
    return [
        json.loads(x) for x in (data_dir / "normalized" / f"{rtype}.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def _rewrite(data_dir: Path, rtype: str, records: list[dict]) -> None:
    (data_dir / "normalized" / f"{rtype}.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records), encoding="utf-8"
    )


@pytest.fixture
def collected(project: Fixture, scanner) -> Fixture:
    write(project.repo, "tests/unit/test_app.py", "def test_ok(): pass\n")
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert outcome.run_log["errors"] == []
    assert outcome.validation["status"] == "PASS", outcome.validation["errors"]
    return project


def test_full_run_generates_records_and_reports(collected: Fixture) -> None:
    d = collected.data_dir
    for rel in (
        "validation/validation_report.json",
        "validation/validation_report.md",
        "validation/duplicate_report.json",
        "validation/security_report.json",
        "metadata/dataset_metadata.json",
        "metadata/collection_summary.md",
    ):
        assert (d / rel).is_file(), rel
    assert len(list((d / "metadata").glob("collection-*.json"))) == 1
    meta = json.loads((d / "metadata/dataset_metadata.json").read_text(encoding="utf-8"))
    assert meta["records_by_type"]["commit"] == 4
    assert meta["records_by_type"]["test_execution"] == 4
    assert meta["test_outcomes"] == {"error": 1, "failed": 1, "passed": 1, "skipped": 1}
    assert meta["size_bytes"]["normalized"] > 0


def test_derived_links_connect_defect_fix_and_requirement(collected: Fixture) -> None:
    res = _jsonl(collected.data_dir, "bug_resolution")[0]
    assert {
        "record_id": f"dt:commit:{collected.shas['second']}",
        "relation": "fixed_by_commit",
        "evidence": "derived:commit trailer Defect",
    } in res["related_records"]
    req = _jsonl(collected.data_dir, "requirement")[0]
    relations = {(r["relation"], r["record_id"]) for r in req["related_records"]}
    assert ("implemented_by_task", "dt:task:TASK-0001") in relations
    assert ("referenced_by_commit", f"dt:commit:{collected.shas['root']}") in relations


def test_incremental_rerun_adds_nothing_then_only_new_work(collected: Fixture, scanner) -> None:
    before = {p.name: p.read_text(encoding="utf-8") for p in (collected.data_dir / "normalized").glob("*.jsonl")}
    again = run_collection(collected.repo, collected.data_dir, scanner=scanner)
    assert (again.run_log["records_new"], again.run_log["records_updated"]) == (0, 0)
    after = {p.name: p.read_text(encoding="utf-8") for p in (collected.data_dir / "normalized").glob("*.jsonl")}
    assert after == before  # byte-identical, collected_at preserved

    write(collected.repo, "src/more.py", "Y = 3\n")
    sha = commit(collected.repo, "Add more\n\nTask: TASK-0001")
    third = run_collection(collected.repo, collected.data_dir, scanner=scanner)
    files_in_commit = len(collected.git("show", "--name-only", "--format=", sha).split())
    assert third.run_log["by_collector"]["git"]["new"] == 1 + files_in_commit  # the commit + its code changes
    assert third.validation["status"] == "PASS"
    ids = [r["record_id"] for r in _jsonl(collected.data_dir, "commit")]
    assert len(ids) == len(set(ids)) == 5 and f"dt:commit:{sha}" in ids


def test_collector_failure_is_reported_and_others_continue(project: Fixture, scanner) -> None:
    write(project.repo, "reports/broken.xml", "<testsuites>")
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert outcome.exit_code == 1
    assert any("[tests] reports/broken.xml" in e for e in outcome.run_log["errors"])
    assert outcome.run_log["by_collector"]["git"]["new"] > 0
    summary = (project.data_dir / "metadata/collection_summary.md").read_text(encoding="utf-8")
    assert "reports/broken.xml" in summary


def test_identical_report_in_two_places_is_a_reported_duplicate(project: Fixture, scanner) -> None:
    write(project.repo, "reports/copy/junit.xml", (project.repo / "reports/runs/r1/junit.xml").read_text())
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert any("duplicate record produced in this run" in e for e in outcome.run_log["errors"])
    ids = [r["record_id"] for r in _jsonl(project.data_dir, "test_run")]
    assert len(ids) == len(set(ids)) == 1


def test_sensitive_findings_mark_records_for_review(project: Fixture, scanner) -> None:
    write(project.repo, "notes.md", "Contact alice" + "@corp-mail.com\n")
    commit(project.repo, "Add notes\n\nTask: TASK-0001")
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert outcome.validation["export_allowed"] is False
    security = json.loads((project.data_dir / "validation/security_report.json").read_text(encoding="utf-8"))
    assert security["findings_by_kind"].get("email_address", 0) >= 1
    assert "corp-mail.com" not in json.dumps(security)


# --- validator checks: tamper with a valid dataset and expect the specific error ------------


def _errors(collected: Fixture) -> set[str]:
    return {e["check"] for e in validate(collected.data_dir, collected.repo)["errors"]}


def test_schema_violation_and_missing_field(collected: Fixture) -> None:
    tasks = _jsonl(collected.data_dir, "task")
    del tasks[0]["payload"]["title"]
    tasks[0]["classification"] = "made_up"
    _rewrite(collected.data_dir, "task", tasks)
    report = validate(collected.data_dir, collected.repo)
    messages = [e["message"] for e in report["errors"] if e["check"] == "schema"]
    assert any("'title' is a required property" in m for m in messages)
    assert any("made_up" in m for m in messages)
    assert report["status"] == "FAIL"


def test_duplicate_ids_detected(collected: Fixture) -> None:
    tasks = _jsonl(collected.data_dir, "task")
    _rewrite(collected.data_dir, "task", tasks + tasks)
    assert "duplicate_id" in _errors(collected)
    dup = json.loads((collected.data_dir / "validation/duplicate_report.json").read_text(encoding="utf-8"))
    assert dup["duplicate_count"] == 1


def test_dangling_reference_detected(collected: Fixture) -> None:
    tasks = _jsonl(collected.data_dir, "task")
    tasks[0]["related_records"].append(
        {"record_id": "dt:requirement:REQ-9999", "relation": "implements_requirement", "evidence": "test"}
    )
    _rewrite(collected.data_dir, "task", tasks)
    assert "dangling_reference" in _errors(collected)


def test_missing_provenance_detected(collected: Fixture) -> None:
    runs = _jsonl(collected.data_dir, "test_run")
    (collected.data_dir / runs[0]["provenance"]["raw_ref"]).unlink()
    tasks = _jsonl(collected.data_dir, "task")
    tasks[0]["provenance"]["raw_ref"] = "git:" + "0" * 40 + ":nope.md"
    _rewrite(collected.data_dir, "task", tasks)
    errors = [e for e in validate(collected.data_dir, collected.repo)["errors"] if e["check"] == "missing_provenance"]
    assert len(errors) >= 2


@pytest.mark.parametrize(
    ("value", "check"),
    [
        ("yesterday", "invalid_timestamp"),
        ("2026-12-01T10:00:00", "invalid_timestamp"),
        ("2999-01-01T00:00:00Z", "future_timestamp"),
    ],
)
def test_invalid_timestamps_detected(collected: Fixture, value: str, check: str) -> None:
    tasks = _jsonl(collected.data_dir, "task")
    tasks[0]["created_at"] = value
    _rewrite(collected.data_dir, "task", tasks)
    assert check in _errors(collected)


def test_invalid_and_unknown_shas_detected(collected: Fixture) -> None:
    commits = _jsonl(collected.data_dir, "commit")
    commits[0]["payload"]["parents"] = ["abc123"]
    commits[1]["payload"]["diff_base"] = None
    commits[1]["provenance"]["source_commit"] = "f" * 40
    _rewrite(collected.data_dir, "commit", commits)
    errors = _errors(collected)
    assert {"invalid_sha", "unknown_commit"} <= errors


def test_unsupported_and_binary_files_detected(collected: Fixture) -> None:
    (collected.data_dir / "normalized" / "tool.exe").write_bytes(b"MZ\0\0")
    (collected.data_dir / "raw" / "junit" / "blob.json").write_bytes(b"{\0}")
    assert {"unsupported_file", "binary_file"} <= _errors(collected)


def test_unscanned_records_block_validation(collected: Fixture) -> None:
    tasks = _jsonl(collected.data_dir, "task")
    tasks[0]["redaction"] = {"status": "not_scanned", "scanner": None, "findings": []}
    _rewrite(collected.data_dir, "task", tasks)
    assert "not_scanned" in _errors(collected)


def test_all_schemas_are_valid_draft_2020_12() -> None:
    assert len(load_validators()) == 12


def test_collect_all_cli(project: Fixture) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "collect_all.py"),
            "--repo",
            str(project.repo),
            "--data-dir",
            str(project.data_dir),
        ],
        capture_output=True,
        text=True,
        cwd=project.repo,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "validation: PASS" in proc.stdout
    proc2 = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "validate_dataset.py"),
            "--repo",
            str(project.repo),
            "--data-dir",
            str(project.data_dir),
        ],
        capture_output=True,
        text=True,
    )
    assert proc2.returncode == 0 and "PASS" in proc2.stdout


# --- DEF-0004 regression: regression-test links only to executions that exist -----------------


def test_regression_link_only_when_test_is_in_verification_run(project: Fixture, scanner) -> None:
    # tests/unit/test_app.py does not exist here, so the run's node ids cannot be mapped to the
    # declared regression test: the link must be omitted and the gap reported, not left dangling.
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert outcome.validation["status"] == "PASS", outcome.validation["errors"]
    res = _jsonl(project.data_dir, "bug_resolution")[0]
    assert not [r for r in res["related_records"] if r["relation"] == "regression_test"]
    assert any(
        "regression test tests/unit/test_app.py::test_ok is not in verification run" in n
        for n in outcome.run_log["notes"]
    )


# --- DEF-0003 regression: untracked files make the tree dirty; errata corrections ------------


def test_worktree_dirty_counts_untracked_files(project: Fixture) -> None:
    from collector.common import worktree_changes_sha256, worktree_dirty

    assert worktree_dirty(project.repo) is False  # reports/ is git-ignored in the fixture repo
    write(project.repo, "src/brand_new.py", "Z = 1\n")  # untracked, not ignored
    assert worktree_dirty(project.repo) is True
    first = worktree_changes_sha256(project.repo)
    write(project.repo, "src/brand_new.py", "Z = 2\n")
    assert worktree_changes_sha256(project.repo) != first


def test_errata_corrects_run_metadata_and_is_recorded(project: Fixture, scanner) -> None:
    write(
        project.repo,
        "reports/runs/r1/meta.errata.json",
        json.dumps({"corrections": {"worktree_dirty": True}, "reason": "untracked files were ignored (DEF-0003)"}),
    )
    run_collection(project.repo, project.data_dir, scanner=scanner)
    run = _jsonl(project.data_dir, "test_run")[0]
    assert run["payload"]["worktree_dirty"] is True and run["provenance"]["worktree_state"] == "dirty"
    assert "corrected by meta.errata.json (worktree_dirty)" in run["provenance"]["capture_method"]
    original = json.loads((project.repo / "reports/runs/r1/meta.json").read_text())
    assert original["worktree_dirty"] is False  # original evidence untouched
    assert list((project.data_dir / "raw" / "junit").glob("*.errata.json"))


def test_malformed_errata_is_an_error(project: Fixture, scanner) -> None:
    write(
        project.repo,
        "reports/runs/r1/meta.errata.json",
        json.dumps({"corrections": {"worktree_dirty": True}}),
    )
    outcome = run_collection(project.repo, project.data_dir, scanner=scanner)
    assert any("errata needs" in e for e in outcome.run_log["errors"])
