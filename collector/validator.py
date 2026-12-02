"""Validate the collected dataset and write reports to ``<data_dir>/validation/``.

Checks: JSON Schema conformance (collector/schemas), duplicate ids, unreadable lines, dangling
references, provenance (raw_ref resolvable, content hash present), timestamps, commit SHA format
and existence in the repository, unsupported or binary files in the dataset folder, and the
redaction status set by the sensitive-data scan.

Outputs: validation_report.json, validation_report.md, duplicate_report.json, security_report.json.
"""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from collector import SCHEMA_VERSION, __version__
from collector.common import SHA_RE, fs_path, git, git_env, parse_utc, utc_now
from collector.store import RecordStore

SCHEMA_DIR = Path(__file__).parent / "schemas"
ALLOWED_FILES = {
    "normalized": {".jsonl"},
    "raw": {".json", ".xml", ".md", ".log", ".txt"},
    "validation": {".json", ".md"},
    "metadata": {".json", ".md"},
}
CLOCK_SKEW = timedelta(minutes=5)


@dataclass
class Issue:
    severity: str  # error | warning
    check: str
    record_id: str | None
    message: str


def load_validators() -> dict[str, Draft202012Validator]:
    schemas = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SCHEMA_DIR.glob("*.schema.json"))]
    registry = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in schemas])
    validators = {}
    for schema in schemas:
        Draft202012Validator.check_schema(schema)
        name = schema["$id"].rsplit("/", 1)[-1].removesuffix(".schema.json")
        if name != "envelope":
            validators[name] = Draft202012Validator(schema, registry=registry)
    return validators


def _existing_commits(repo: Path, shas: set[str]) -> set[str]:
    if not shas:
        return set()
    proc = subprocess.run(
        ["git", "cat-file", "--batch-check"],
        cwd=repo,
        capture_output=True,
        text=True,
        input="".join(f"{s}^{{commit}}\n" for s in sorted(shas)),
        env=git_env(),
    )
    found = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "commit":
            found.add(parts[0])
    return found


def _reachable_commits(repo: Path) -> set[str]:
    """Commits reachable from any branch, remote-tracking branch or tag (what the git collector walks)."""
    return set(git(repo, "rev-list", "--branches", "--remotes", "--tags", check=False).split())


# Record types whose source is a file in the repository working tree. When that file disappears the
# record is stale (DEF-0007). Test results and evidence logs are excluded: their verbatim copy in
# raw/ is the authoritative source, and local report files are routinely cleaned up.
FILE_BACKED_TYPES = {"requirement", "task", "adr", "defect", "bug_investigation", "bug_resolution", "documentation"}


def _git_object_exists(repo: Path, spec: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", spec], cwd=repo, capture_output=True, env=git_env()).returncode == 0


def validate(data_dir: Path, repo: Path) -> dict[str, Any]:
    store = RecordStore(data_dir).load()
    issues: list[Issue] = []
    validators = load_validators()
    now = datetime.now(UTC)

    for message in store.load_errors:
        issues.append(Issue("error", "unreadable_record", None, message))
    for dup in store.duplicates:
        issues.append(
            Issue(
                "error",
                "duplicate_id",
                dup.record_id,
                f"appears {len(dup.locations)} times: " + ", ".join(dup.locations),
            )
        )

    shas: set[str] = set()
    for rid, record in store.records.items():
        rtype = record.get("record_type")
        validator = validators.get(rtype)
        if validator is None:
            issues.append(Issue("error", "unknown_record_type", rid, f"no schema for record_type {rtype!r}"))
            continue
        for err in sorted(validator.iter_errors(record), key=lambda e: list(e.absolute_path)):
            where = "/".join(str(p) for p in err.absolute_path) or "(record)"
            issues.append(Issue("error", "schema", rid, f"{where}: {err.message}"))
        if not rid.startswith(f"dt:{rtype}:"):
            issues.append(Issue("error", "id_format", rid, "record_id does not match record_type"))

        # timestamps
        stamps = {}
        for field in ("created_at", "collected_at"):
            value = record.get(field)
            try:
                stamps[field] = parse_utc(value)
            except (TypeError, ValueError, AttributeError):
                issues.append(Issue("error", "invalid_timestamp", rid, f"{field}={value!r}"))
                continue
            if stamps[field] > now + CLOCK_SKEW:
                issues.append(Issue("error", "future_timestamp", rid, f"{field}={value}"))
        if len(stamps) == 2 and stamps["created_at"] > stamps["collected_at"] + CLOCK_SKEW:
            issues.append(Issue("error", "timestamp_order", rid, "created_at is after collected_at"))

        # references
        for rel in record.get("related_records", []):
            if rel.get("record_id") not in store.records:
                issues.append(
                    Issue(
                        "error",
                        "dangling_reference",
                        rid,
                        f"{rel.get('relation')} -> {rel.get('record_id')} (not in dataset)",
                    )
                )

        # provenance
        prov = record.get("provenance") or {}
        raw_ref = prov.get("raw_ref")
        if not prov.get("capture_method") or not prov.get("content_sha256"):
            issues.append(Issue("error", "missing_provenance", rid, "capture_method/content_sha256 missing"))
        if raw_ref is None:
            issues.append(Issue("warning", "missing_provenance", rid, "no raw_ref"))
        elif raw_ref.startswith("git:"):
            if not _git_object_exists(repo, raw_ref[4:]):
                issues.append(Issue("error", "missing_provenance", rid, f"git object {raw_ref} not found"))
        elif not fs_path(data_dir / raw_ref).is_file():
            issues.append(Issue("error", "missing_provenance", rid, f"raw file {raw_ref} not found"))

        # SHAs
        payload = record.get("payload") or {}
        candidates = [
            prov.get("source_commit"),
            payload.get("sha"),
            payload.get("commit_sha"),
            payload.get("diff_base"),
            *payload.get("parents", []),
        ]
        for value in candidates:
            if value is None:
                continue
            if not isinstance(value, str) or not SHA_RE.match(value):
                issues.append(Issue("error", "invalid_sha", rid, f"{value!r} is not a 40-hex commit SHA"))
            else:
                shas.add(value)
        if rtype == "code_change" and payload.get("is_binary"):
            issues.append(Issue("warning", "binary_content", rid, f"binary file {payload.get('path')} (no diff)"))

    existing = _existing_commits(repo, shas)
    for rid, record in store.records.items():
        prov, payload = record.get("provenance") or {}, record.get("payload") or {}
        for value in {
            prov.get("source_commit"),
            payload.get("sha"),
            payload.get("commit_sha"),
            *payload.get("parents", []),
        }:
            if isinstance(value, str) and SHA_RE.match(value) and value not in existing:
                issues.append(Issue("error", "unknown_commit", rid, f"{value} not found in repository"))

    # stale records: the source is gone. Reported only; deleting a record needs an owner decision.
    reachable = _reachable_commits(repo)
    for rid, record in sorted(store.records.items()):
        rtype, payload = record.get("record_type"), record.get("payload") or {}
        uri = (record.get("source") or {}).get("uri")
        if rtype in FILE_BACKED_TYPES and uri and not fs_path(repo / uri).exists():
            issues.append(
                Issue("warning", "stale_record", rid, f"source file {uri} no longer exists in the repository")
            )
        elif rtype in ("commit", "code_change") and reachable:
            sha = payload.get("sha") if rtype == "commit" else payload.get("commit_sha")
            if isinstance(sha, str) and sha not in reachable:
                issues.append(
                    Issue(
                        "warning",
                        "stale_record",
                        rid,
                        f"commit {sha[:12]} is no longer reachable from any branch, remote-tracking branch or tag",
                    )
                )

    # files in the dataset folder
    for path in sorted(p for p in fs_path(data_dir).rglob("*") if p.is_file()):
        rel = Path(str(path).replace(str(fs_path(data_dir)), "").lstrip("\\/"))
        top = rel.parts[0] if rel.parts else ""
        allowed = ALLOWED_FILES.get(top)
        if allowed is None or path.suffix.lower() not in allowed:
            if top not in {"approvals", "batches", "dashboard", "state"}:
                issues.append(Issue("error", "unsupported_file", None, rel.as_posix()))
            continue
        with open(path, "rb") as fh:
            if b"\0" in fh.read(8192):
                issues.append(Issue("error", "binary_file", None, rel.as_posix()))

    # redaction
    status_counts = Counter((r.get("redaction") or {}).get("status", "missing") for r in store.records.values())
    findings = []
    for rid, record in sorted(store.records.items()):
        red = record.get("redaction") or {}
        if red.get("status") == "not_scanned":
            issues.append(Issue("error", "not_scanned", rid, "sensitive-data scan has not run"))
        for f in red.get("findings", []):
            findings.append({"record_id": rid, "record_type": record["record_type"], **f})

    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    needs_review = status_counts.get("needs_review", 0)
    report = {
        "generated_at": utc_now(),
        "tool": f"devtrace-collector/{__version__}",
        "schema_version": SCHEMA_VERSION,
        "status": "FAIL" if errors else "PASS",
        "records_total": len(store.records),
        "records_by_type": dict(sorted(Counter(r["record_type"] for r in store.records.values()).items())),
        "errors_by_check": dict(sorted(Counter(i.check for i in errors).items())),
        "warnings_by_check": dict(sorted(Counter(i.check for i in warnings).items())),
        "redaction_status": dict(sorted(status_counts.items())),
        "export_allowed": False,
        "export_note": (
            "No export tooling exists in M1. Any external delivery requires owner review of every "
            f"needs_review record ({needs_review} now) and a recorded approval (planned for M11)."
        ),
        "errors": [asdict(i) for i in errors],
        "warnings": [asdict(i) for i in warnings],
    }
    out = data_dir / "validation"
    fs_path(out).mkdir(parents=True, exist_ok=True)
    _write_json(out / "validation_report.json", report)
    _write_json(
        out / "duplicate_report.json",
        {
            "generated_at": report["generated_at"],
            "duplicates": [asdict(d) for d in store.duplicates],
            "duplicate_count": len(store.duplicates),
        },
    )
    _write_json(
        out / "security_report.json",
        {
            "generated_at": report["generated_at"],
            "scanner": "devtrace-sensitive/1",
            "records_needing_review": needs_review,
            "findings_by_kind": dict(sorted(Counter(f["kind"] for f in findings).items())),
            "findings": findings,
            "note": "Matched values are never stored; fingerprints are the first 12 hex chars of SHA-256 of the match.",
        },
    )
    fs_path(out / "validation_report.md").write_text(_markdown(report, findings), encoding="utf-8", newline="\n")
    return report


def _write_json(path: Path, data: Any) -> None:
    fs_path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _markdown(report: dict[str, Any], findings: list[dict[str, Any]]) -> str:
    lines = [
        "# Dataset validation report",
        "",
        f"- Generated: {report['generated_at']} by {report['tool']} (schema {report['schema_version']})",
        f"- **Status: {report['status']}** - {len(report['errors'])} errors, {len(report['warnings'])} warnings",
        f"- Records: {report['records_total']}",
        f"- Export allowed: **{'yes' if report['export_allowed'] else 'no'}** - {report['export_note']}",
        "",
        "## Records by type",
        "",
        "| Type | Count |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in report["records_by_type"].items()],
        "",
        "## Redaction status",
        "",
        "| Status | Records |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in report["redaction_status"].items()],
        "",
        "## Errors by check",
        "",
    ]
    lines += ([f"- {k}: {v}" for k, v in report["errors_by_check"].items()] or ["None."]) + [""]
    lines += ["## Warnings by check", ""]
    lines += ([f"- {k}: {v}" for k, v in report["warnings_by_check"].items()] or ["None."]) + [""]
    if report["errors"]:
        lines += ["## Errors (first 50)", "", "| Check | Record | Message |", "|---|---|---|"]
        lines += [
            f"| {e['check']} | `{e['record_id']}` | {e['message'].replace('|', '/')} |" for e in report["errors"][:50]
        ] + [""]
    kinds = Counter(f["kind"] for f in findings)
    lines += ["## Sensitive-data findings", ""]
    lines += [f"- {k}: {v} finding(s)" for k, v in sorted(kinds.items())] or ["None."]
    lines += [
        "",
        "Details (record, field, fingerprint) are in security_report.json. Values are not stored.",
        "",
    ]
    return "\n".join(lines)
