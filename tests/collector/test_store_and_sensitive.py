import json
from pathlib import Path

import pytest

from collector.sensitive import SensitiveScanner
from collector.store import RecordStore


def _rec(rid: str, value: str = "a") -> dict:
    return {"record_id": rid, "record_type": "task", "collected_at": None, "payload": {"v": value}}


def test_store_dedupes_and_tracks_changes(tmp_path: Path) -> None:
    store = RecordStore(tmp_path).load()
    store.put(_rec("dt:task:TASK-0001"))
    first = store.save()
    assert first.new == ["dt:task:TASK-0001"]
    stamp = store.records["dt:task:TASK-0001"]["collected_at"]

    again = RecordStore(tmp_path).load()
    again.put(_rec("dt:task:TASK-0001"))  # same content, collected_at reset by collector
    summary = again.save()
    assert (summary.new, summary.updated, summary.unchanged) == ([], [], 1)
    assert again.records["dt:task:TASK-0001"]["collected_at"] == stamp

    changed = RecordStore(tmp_path).load()
    changed.put(_rec("dt:task:TASK-0001", "b"))
    assert changed.save().updated == ["dt:task:TASK-0001"]
    lines = (tmp_path / "normalized" / "task.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_store_reports_duplicates_and_bad_lines(tmp_path: Path) -> None:
    folder = tmp_path / "normalized"
    folder.mkdir()
    line = json.dumps(_rec("dt:task:TASK-0001"))
    (folder / "task.jsonl").write_text(f'{line}\n{line}\nnot json\n{{"x": 1}}\n')
    store = RecordStore(tmp_path).load()
    assert [d.record_id for d in store.duplicates] == ["dt:task:TASK-0001"]
    assert store.duplicates[0].locations == ["task.jsonl:1", "task.jsonl:2"]
    assert len(store.load_errors) == 2


FAKE = {
    "anthropic_api_key": "sk-" + "ant-" + "api03-" + "A" * 40,
    "github_token": "gh" + "p_" + "C" * 36,
    "private_key_block": "-----BEGIN " + "PRIVATE KEY-----",
    "password_assignment": "pass" + 'word = "' + "hunter2hunter2" + '"',
    "url_credentials": "postgresql://user:" + "s3cret@db.internal/app",
    "windows_user_path": "C:\\Users\\" + "alice\\project\\file.py",
    "posix_home_path": "/home/" + "alice/project",
    "email_address": "alice" + "@corp-mail.com",
    "public_ip_address": "8.8." + "4.4",
    "hostname": "seen on BuildHost-Test today",
    "confidential_marker": "CONFIDENTIAL" + " draft",
    "owner_listed_term": "ProjectNightjar plans",
}


@pytest.mark.parametrize("kind", sorted(FAKE))
def test_scanner_detects_each_kind(kind: str) -> None:
    scanner = SensitiveScanner(hostname="buildhost-test", extra_terms=["projectnightjar"])
    assert kind in {k for k, _ in scanner.scan_text(FAKE[kind])}


@pytest.mark.parametrize(
    "text",
    [
        "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
        "12345+someone@users.noreply.github.com",
        "test@example.invalid and a@example.com",
        "http://localhost:6333 and 127.0.0.1 and 10.1.2.3",
        "C:\\Users\\Public\\shared",
        "postgresql+asyncpg://localhost:5432/devtrace",
        "the word confidential in lower case",
    ],
)
def test_scanner_ignores_allowlisted_values(text: str) -> None:
    assert SensitiveScanner(hostname="buildhost-test", extra_terms=[]).scan_text(text) == []


def test_scan_record_never_stores_matched_values() -> None:
    scanner = SensitiveScanner(hostname="buildhost-test", extra_terms=[])
    record = {
        "record_id": "dt:x:1",
        "payload": {"diff": FAKE["github_token"], "ok": "fine"},
        "provenance": {"content_sha256": "0" * 64},
    }
    result = scanner.scan_record(record)
    assert result["status"] == "needs_review"
    assert result["findings"] == [
        {"kind": "github_token", "field": "payload.diff", "fingerprint": result["findings"][0]["fingerprint"]}
    ]
    assert FAKE["github_token"] not in json.dumps(result)
    assert scanner.scan_record({"payload": {"ok": "fine"}})["status"] == "clean"
