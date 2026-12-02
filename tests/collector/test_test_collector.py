import pytest

from collector.common import Repository, record_id
from collector.test_collector import classname_to_nodeid, collect_tests, parse_junit, run_native_key

from .conftest import JUNIT, Fixture, write

REPO = Repository(name="test/repo", remote=None, visibility=None)


def test_parse_junit_outcomes_messages_and_durations() -> None:
    parsed = parse_junit(JUNIT.encode())
    cases = {c["name"]: c for c in parsed["cases"]}
    assert [c["outcome"] for c in parsed["cases"]] == ["passed", "failed", "error", "skipped"]
    assert cases["test_bad"]["message"] == "assert 1 == 2"
    assert "tests/unit/test_app.py:5: AssertionError" in cases["test_bad"]["traceback"]
    assert cases["test_err"]["error_type"] == "RuntimeError"
    assert cases["test_bad"]["time"] == 0.02
    assert parsed["declared"] == {"tests": 4, "failures": 1, "errors": 1, "skipped": 1}
    assert parsed["hostname"] == "buildhost-test"


def test_run_and_executions_with_commit_linkage(project: Fixture) -> None:
    write(project.repo, "tests/unit/test_app.py", "def test_ok(): pass\n")
    result = collect_tests(project.repo, project.data_dir, REPO)
    assert result.errors == []
    run = next(d for d in result.records if d.record_type == "test_run")
    assert run.payload["counts"] == {"tests": 4, "passed": 1, "failed": 1, "errors": 1, "skipped": 1}
    assert run.payload["commit_sha"] == project.shas["second"]
    assert run.payload["started_at"] == "2026-12-01T04:30:00Z"
    assert run.payload["hostname_sha256"] and "buildhost-test" not in str(run.to_record())
    assert run.provenance["worktree_state"] == "committed"
    assert {
        "record_id": record_id("commit", project.shas["second"]),
        "relation": "ran_on_commit",
        "evidence": "meta.json: head_sha",
    } in run.related_records
    execs = {d.payload["nodeid"]: d.payload for d in result.records if d.record_type == "test_execution"}
    assert set(execs) == {
        "tests/unit/test_app.py::test_ok",
        "tests/unit/test_app.py::test_bad",
        "tests/unit/test_app.py::TestGroup::test_err",
        "tests/unit/test_app.py::test_skip",
    }
    assert execs["tests/unit/test_app.py::test_ok"]["category"] == "unit"
    assert (project.data_dir / run.provenance["raw_ref"]).is_file()


def test_report_without_metadata_has_no_commit(project: Fixture) -> None:
    write(project.repo, "reports/loose.xml", JUNIT)
    result = collect_tests(project.repo, project.data_dir, REPO)
    loose = next(
        d for d in result.records if d.record_type == "test_run" and d.payload["report_path"] == "reports/loose.xml"
    )
    assert loose.payload["commit_sha"] is None and loose.payload["worktree_dirty"] is None
    assert loose.provenance["worktree_state"] == "unknown" and loose.related_records == []


def test_naive_timestamp_is_not_guessed(project: Fixture) -> None:
    write(project.repo, "reports/naive.xml", JUNIT.replace("+05:30", ""))
    result = collect_tests(project.repo, project.data_dir, REPO)
    run = next(
        d for d in result.records if d.record_type == "test_run" and d.payload["report_path"] == "reports/naive.xml"
    )
    assert run.payload["started_at"] is None
    assert "modification time" in run.provenance["capture_method"]
    assert any("no timezone" in n for n in result.notes)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("<testsuites><testsuite>", "invalid XML"),
        ("<coverage line-rate='1'/>", "not a JUnit report"),
    ],
)
def test_bad_reports_are_reported_and_others_still_collected(project: Fixture, content: str, message: str) -> None:
    write(project.repo, "reports/broken.xml", content)
    result = collect_tests(project.repo, project.data_dir, REPO)
    assert any("reports/broken.xml" in e and message in e for e in result.errors)
    assert any(d.record_type == "test_run" for d in result.records)


def test_count_mismatch_is_noted(project: Fixture) -> None:
    write(project.repo, "reports/mismatch.xml", JUNIT.replace('tests="4"', 'tests="9"'))
    result = collect_tests(project.repo, project.data_dir, REPO)
    assert any("declared suite counts" in n for n in result.notes)


def test_run_key_is_content_based() -> None:
    assert run_native_key(b"a") == run_native_key(b"a") != run_native_key(b"b")


def test_classname_to_nodeid_falls_back_without_file(tmp_path) -> None:
    assert classname_to_nodeid(tmp_path, "pkg.mod", "test_x") == ("pkg.mod::test_x", None)
