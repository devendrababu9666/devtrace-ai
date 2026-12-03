"""Collect real test executions from JUnit XML reports (as written by ``pytest --junitxml``).

Each report file becomes one ``test_run`` record plus one ``test_execution`` record per test case.
Commit linkage comes only from a sidecar metadata file written at run time
(``<report>.meta.json`` or ``meta.json`` next to ``junit.xml``, see scripts/run_tests.py).
Reports without one keep ``commit_sha: null`` and ``worktree_state: unknown``.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from collector.common import (
    SHA_RE,
    TOOL,
    CollectorResult,
    RecordDraft,
    Repository,
    fs_path,
    link,
    record_id,
    sha256_bytes,
    sha256_text,
    to_utc,
)


def run_native_key(report_bytes: bytes) -> str:
    """Deterministic run key: identical report content -> same record, so re-collection never duplicates."""
    return sha256_bytes(report_bytes)[:16]


def nodeid_record_id(run_key: str, nodeid: str) -> str:
    return record_id("test_execution", f"{run_key}:{nodeid}")


def classname_to_nodeid(repo: Path, classname: str, name: str) -> tuple[str, str | None]:
    """Turn JUnit ``classname`` + ``name`` into a pytest-style node id and its file (if found)."""
    parts = classname.split(".") if classname else []
    for i in range(len(parts), 0, -1):
        candidate = "/".join(parts[:i]) + ".py"
        if fs_path(repo / candidate).is_file():
            return "::".join([candidate, *parts[i:], name]), candidate
    return (f"{classname}::{name}" if classname else name), None


def category_for(file: str | None) -> str:
    if file and file.startswith("tests/"):
        parts = file.split("/")
        return parts[1] if len(parts) > 2 else "tests"
    return "uncategorized"


def _find_meta(report: Path) -> Path | None:
    for candidate in (report.with_suffix(".meta.json"), report.parent / "meta.json"):
        if fs_path(candidate).is_file() and (candidate.name != "meta.json" or report.name == "junit.xml"):
            return candidate
    return None


def _errata_for(meta_path: Path) -> Path | None:
    """Optional correction file written later by a person, never by the test run itself.

    ``meta.errata.json`` (or ``<stem>.errata.json``) holds ``{"corrections": {...}, "reason": "..."}``.
    The original metadata file is left untouched and both are kept in raw/.
    """
    name = meta_path.name.removesuffix(".meta.json") if meta_path.name.endswith(".meta.json") else meta_path.stem
    candidate = meta_path.with_name(f"{name}.errata.json")
    return candidate if fs_path(candidate).is_file() else None


def _float(value: str | None) -> float | None:
    try:
        return round(float(value), 6) if value is not None else None
    except ValueError:
        return None


def parse_junit(xml_bytes: bytes) -> dict[str, Any]:
    """Parse a JUnit XML document into suites and cases. Raises ValueError for non-JUnit XML."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"invalid XML: {exc}") from exc
    if root.tag == "testsuites":
        suites = root.findall("testsuite")
    elif root.tag == "testsuite":
        suites = [root]
    else:
        raise ValueError(f"not a JUnit report (root element <{root.tag}>)")
    cases, first = [], suites[0] if suites else None
    for suite in suites:
        for case in suite.iter("testcase"):
            outcome, detail = "passed", None
            for tag in ("failure", "error", "skipped"):
                el = case.find(tag)
                if el is not None:
                    outcome, detail = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag], el
                    break
            cases.append(
                {
                    "classname": case.get("classname", ""),
                    "name": case.get("name", ""),
                    "time": _float(case.get("time")),
                    "outcome": outcome,
                    "message": detail.get("message") if detail is not None else None,
                    "error_type": detail.get("type") if detail is not None else None,
                    "traceback": (detail.text or "").strip() or None if detail is not None else None,
                }
            )
    declared = {k: sum(int(s.get(k, 0) or 0) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    return {
        "suite_name": first.get("name") if first is not None else None,
        "timestamp": first.get("timestamp") if first is not None else None,
        "hostname": first.get("hostname") if first is not None else None,
        "time": sum(_float(s.get("time")) or 0 for s in suites) if suites else None,
        "declared": declared,
        "cases": cases,
    }


def collect_tests(
    repo: Path, data_dir: Path, repository: Repository, reports_dir: Path | None = None
) -> CollectorResult:
    result = CollectorResult(name="tests")
    reports_dir = reports_dir or repo / "reports"
    if not reports_dir.exists():
        result.notes.append(f"no reports directory at {reports_dir}")
        return result
    for report in sorted(reports_dir.rglob("*.xml")):
        try:
            result.records.extend(_collect_report(repo, data_dir, repository, report, result))
        except (ValueError, OSError) as exc:
            result.errors.append(f"{_rel(repo, report)}: {exc}")
    return result


def _rel(repo: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _collect_report(
    repo: Path, data_dir: Path, repository: Repository, report: Path, result: CollectorResult
) -> list[RecordDraft]:
    data = fs_path(report).read_bytes()
    parsed = parse_junit(data)
    run_key = run_native_key(data)
    rel = _rel(repo, report)

    raw_dir = data_dir / "raw" / "junit"
    fs_path(raw_dir).mkdir(parents=True, exist_ok=True)
    raw_xml = raw_dir / f"{sha256_bytes(data)}.xml"
    if not fs_path(raw_xml).exists():
        fs_path(raw_xml).write_bytes(data)

    meta_path = _find_meta(report)
    meta: dict[str, Any] = {}
    errata_note = ""
    if meta_path:
        meta = json.loads(fs_path(meta_path).read_text(encoding="utf-8"))
        shutil.copyfile(fs_path(meta_path), fs_path(raw_dir / f"{sha256_bytes(data)}.meta.json"))
        errata_path = _errata_for(meta_path)
        if errata_path:
            errata = json.loads(fs_path(errata_path).read_text(encoding="utf-8"))
            corrections = errata.get("corrections", {})
            if not isinstance(corrections, dict) or not errata.get("reason"):
                raise ValueError(f"{errata_path.name}: errata needs 'corrections' (object) and 'reason'")
            meta = {**meta, **corrections}
            shutil.copyfile(fs_path(errata_path), fs_path(raw_dir / f"{sha256_bytes(data)}.errata.json"))
            errata_note = (
                f"; metadata corrected by {errata_path.name} ({', '.join(sorted(corrections))}): {errata['reason']}"
            )
    commit_sha = (
        meta.get("head_sha") if isinstance(meta.get("head_sha"), str) and SHA_RE.match(meta["head_sha"]) else None
    )
    dirty = meta.get("worktree_dirty") if isinstance(meta.get("worktree_dirty"), bool) else None
    state = "unknown" if dirty is None else ("dirty" if dirty else "committed")

    started_at, basis = None, "JUnit testsuite timestamp"
    if parsed["timestamp"]:
        try:
            started_at = to_utc(parsed["timestamp"])
        except ValueError:
            result.notes.append(f"{rel}: timestamp {parsed['timestamp']!r} has no timezone; not guessed")
    created_at = started_at
    if created_at is None:
        created_at = to_utc(_dt.datetime.fromtimestamp(fs_path(report).stat().st_mtime, _dt.UTC))
        basis = "report file modification time"

    cases = parsed["cases"]
    counts = {
        "tests": len(cases),
        **{
            k: sum(1 for c in cases if c["outcome"] == v)
            for k, v in (
                ("passed", "passed"),
                ("failed", "failed"),
                ("errors", "error"),
                ("skipped", "skipped"),
            )
        },
    }
    declared = parsed["declared"]
    if (declared["tests"], declared["failures"], declared["errors"], declared["skipped"]) != (
        counts["tests"],
        counts["failed"],
        counts["errors"],
        counts["skipped"],
    ):
        result.notes.append(f"{rel}: declared suite counts {declared} differ from parsed test cases {counts}")

    run_id = record_id("test_run", run_key)
    is_ci = meta.get("trigger") == "ci"
    authorship = {
        "mode": "automated_ci" if is_ci else "automated_local",
        "actors": [],
        "basis": "test runner output",
    }
    provenance = {
        "capture_method": f"JUnit XML parse; created_at = {basis}{errata_note}",
        "raw_ref": f"raw/junit/{raw_xml.name}",
        "content_sha256": sha256_bytes(data),
        "source_commit": commit_sha,
        "worktree_state": state,
    }
    source = {"system": "junit", "native_id": run_key, "uri": rel, "tool": TOOL}
    related = (
        [link(record_id("commit", commit_sha), "ran_on_commit", f"{meta_path.name}: head_sha")]
        if commit_sha and meta_path
        else []
    )

    drafts = [
        RecordDraft(
            record_type="test_run",
            native_key=run_key,
            created_at=created_at,
            source=source,
            repository=repository.as_dict(),
            payload={
                "report_path": rel,
                "report_format": "junit-xml",
                "started_at": started_at,
                "duration_s": _float(str(parsed["time"])) if parsed["time"] is not None else None,
                "hostname_sha256": sha256_text(parsed["hostname"]) if parsed["hostname"] else None,
                "suite_name": parsed["suite_name"],
                "counts": counts,
                "commit_sha": commit_sha,
                "worktree_dirty": dirty,
                "meta_source": _rel(repo, meta_path) if meta_path else None,
                "command": meta.get("command"),
                "exit_code": meta.get("exit_code"),
                "python_version": meta.get("python_version"),
                "platform": meta.get("platform"),
            },
            provenance=provenance,
            authorship=authorship,
            related_records=related,
        )
    ]
    for case in cases:
        nodeid, file = classname_to_nodeid(repo, case["classname"], case["name"])
        drafts.append(
            RecordDraft(
                record_type="test_execution",
                native_key=f"{run_key}:{nodeid}",
                created_at=created_at,
                source={**source, "native_id": f"{run_key}:{nodeid}"},
                repository=repository.as_dict(),
                payload={
                    "run_record_id": run_id,
                    "nodeid": nodeid,
                    "classname": case["classname"],
                    "name": case["name"],
                    "file": file,
                    "category": category_for(file),
                    "outcome": case["outcome"],
                    "duration_s": case["time"],
                    "message": case["message"],
                    "error_type": case["error_type"],
                    "traceback": case["traceback"],
                },
                provenance=provenance,
                authorship=authorship,
                related_records=[link(run_id, "part_of_run", "JUnit testcase in report")],
            )
        )
    return drafts
