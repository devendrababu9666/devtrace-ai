from pathlib import Path

import pytest

from collector.common import Repository, fs_path, record_id
from collector.inputs_collector import (
    FrontMatterError,
    collect_documentation,
    collect_evidence_logs,
    collect_inputs,
    split_front_matter,
)
from collector.test_collector import run_native_key

from .conftest import Fixture, write

REPO = Repository(name="test/repo", remote=None, visibility=None)


def _get(result, rtype, key):
    return next(d for d in result.records if d.record_type == rtype and d.native_key == key)


def test_identifiers_and_fields_are_preserved(project: Fixture) -> None:
    result = collect_inputs(project.repo, project.data_dir, REPO)
    assert result.errors == []
    assert sorted(d.record_id for d in result.records) == sorted(
        [
            "dt:requirement:REQ-0001",
            "dt:task:TASK-0001",
            "dt:adr:ADR-0001",
            "dt:defect:DEF-0001",
            "dt:bug_investigation:DEF-0001",
            "dt:bug_resolution:DEF-0001",
        ]
    )
    req = _get(result, "requirement", "REQ-0001").payload
    assert req["acceptance_criteria"] == ["PDF accepted", "TXT accepted"]
    assert (req["priority"], req["milestone"], req["statement"]) == ("must", "M3", "Users can upload files.")
    adr = _get(result, "adr", "ADR-0001").payload
    assert adr["date"] == "2026-12-01" and adr["decision"] == "Use files." and adr["deciders"] == ["owner"]


def test_created_at_and_provenance_come_from_git(project: Fixture) -> None:
    result = collect_inputs(project.repo, project.data_dir, REPO)
    req = _get(result, "requirement", "REQ-0001")
    assert req.provenance["worktree_state"] == "committed"
    assert req.provenance["source_commit"] == project.shas["root"]
    assert req.provenance["raw_ref"] == f"git:{project.shas['root']}:engineering-inputs/requirements/REQ-0001.md"
    assert req.authorship["mode"] == "human_with_ai"


def test_task_links_to_requirement(project: Fixture) -> None:
    task = _get(collect_inputs(project.repo, project.data_dir, REPO), "task", "TASK-0001")
    assert task.related_records == [
        {
            "record_id": "dt:requirement:REQ-0001",
            "relation": "implements_requirement",
            "evidence": "front matter: requirements",
        }
    ]


def test_defect_produces_report_investigation_and_resolution(project: Fixture) -> None:
    write(project.repo, "tests/unit/test_app.py", "def test_ok(): pass\n")  # so run node ids map to this file
    result = collect_inputs(project.repo, project.data_dir, REPO)
    defect = _get(result, "defect", "DEF-0001").payload
    assert defect["observed_problem"] == "ZeroDivisionError on empty upload."
    assert defect["evidence"] == [{"kind": "log", "ref": "reports/DEF-0001/repro.log"}]
    inv = _get(result, "bug_investigation", "DEF-0001").payload
    assert inv["root_cause"] == "No empty-file guard."
    res = _get(result, "bug_resolution", "DEF-0001")
    run_key = run_native_key((project.repo / "reports/runs/r1/junit.xml").read_bytes())
    relations = {(r["relation"], r["record_id"]) for r in res.related_records}
    assert ("verified_by_run", record_id("test_run", run_key)) in relations
    assert ("regression_test", f"dt:test_execution:{run_key}:tests/unit/test_app.py::test_ok") in relations


def test_evidence_logs_are_collected_only_when_present(project: Fixture) -> None:
    inputs = collect_inputs(project.repo, project.data_dir, REPO)
    logs = collect_evidence_logs(project.repo, project.data_dir, REPO, inputs.records)
    assert [d.native_key for d in logs.records] == ["reports/DEF-0001/repro.log"]
    assert logs.records[0].provenance["worktree_state"] == "uncommitted"
    assert (project.data_dir / logs.records[0].provenance["raw_ref"]).is_file()
    (project.repo / "reports/DEF-0001/repro.log").unlink()
    missing = collect_evidence_logs(project.repo, project.data_dir, REPO, inputs.records)
    assert missing.records == [] and "not found locally" in missing.notes[0]


def test_uncommitted_input_is_flagged_not_hidden(project: Fixture) -> None:
    write(
        project.repo,
        "engineering-inputs/tasks/TASK-0002.md",
        "---\nid: TASK-0002\ntitle: New\n---\nNew task.\n",
    )
    task = _get(collect_inputs(project.repo, project.data_dir, REPO), "task", "TASK-0002")
    assert task.provenance["worktree_state"] == "uncommitted"
    assert task.provenance["source_commit"] is None
    assert "file modification time" in task.provenance["capture_method"]
    assert task.authorship["mode"] == "unknown"


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("TASK-0003.md", "No front matter here.\n", "missing YAML front matter"),
        ("TASK-0004.md", "---\nid: TASK-0099\n---\nx\n", "does not start with its id"),
        ("TASK-0005.md", "---\nid: TASK-5\n---\nx\n", "not a valid TASK-nnnn"),
        ("TASK-0006.md", "---\nid: [unclosed\n---\nx\n", "invalid YAML"),
    ],
)
def test_bad_input_files_are_reported(project: Fixture, name: str, content: str, message: str) -> None:
    write(project.repo, f"engineering-inputs/tasks/{name}", content)
    result = collect_inputs(project.repo, project.data_dir, REPO)
    assert any(name in e and message in e for e in result.errors), result.errors
    assert _get(result, "task", "TASK-0001")  # other files still collected


def test_documentation_and_templates(project: Fixture) -> None:
    write(project.repo, "README.md", "# Restored\n")
    docs = {d.native_key: d for d in collect_documentation(project.repo, project.data_dir, REPO).records}
    assert set(docs) == {"README.md", "engineering-inputs/templates/task.md"}
    assert docs["README.md"].payload["title"] == "Restored"
    template = docs["engineering-inputs/templates/task.md"]
    assert template.classification == "template" and template.payload["doc_kind"] == "template"


def test_split_front_matter_stringifies_dates() -> None:
    meta, body = split_front_matter("---\nid: ADR-0001\ndate: 2026-12-01\n---\nBody\n")
    assert meta == {"id": "ADR-0001", "date": "2026-12-01"} and body.strip() == "Body"
    with pytest.raises(FrontMatterError):
        split_front_matter("---\nid: x\n")


def test_fs_path_prefixes_only_on_windows(tmp_path: Path) -> None:
    assert fs_path(tmp_path, is_windows=False) == tmp_path
    prefixed = fs_path(Path("C:/x/y.md"), is_windows=True)
    assert str(prefixed).startswith("\\\\?\\") and fs_path(prefixed, is_windows=True) == prefixed
