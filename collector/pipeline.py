"""Collection pipeline shared by every CLI in scripts/.

run_collection(): load store -> run collectors -> stage records -> derive reverse links ->
sensitive scan -> save (dedupe by record_id) -> metadata + summary -> validate.
Collector failures are recorded in the run log and make the exit code non-zero; they never stop
the other collectors and are never silently dropped.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from collector import SCHEMA_VERSION, __version__
from collector.common import (
    CollectorError,
    CollectorResult,
    detect_repository,
    fs_path,
    head_sha,
    utc_now,
    worktree_dirty,
)
from collector.git_collector import collect_git
from collector.inputs_collector import collect_documentation, collect_evidence_logs, collect_inputs
from collector.linker import apply_links
from collector.sensitive import SensitiveScanner
from collector.store import RecordStore
from collector.test_collector import collect_tests
from collector.validator import validate

ALL_COLLECTORS = ("git", "inputs", "docs", "tests")


@dataclass
class RunOutcome:
    run_log: dict[str, Any]
    validation: dict[str, Any] | None
    exit_code: int
    results: list[CollectorResult] = field(default_factory=list)


def run_collection(
    repo: Path,
    data_dir: Path,
    collectors: tuple[str, ...] = ALL_COLLECTORS,
    reports_dir: Path | None = None,
    run_validation: bool = True,
    scanner: SensitiveScanner | None = None,
) -> RunOutcome:
    started = utc_now()
    repository = detect_repository(repo)
    store = RecordStore(data_dir).load()
    if store.load_errors or store.duplicates:
        # Saving would rewrite the files without the bad lines and hide the damage (DEF-0005).
        problems = store.load_errors + [
            f"duplicate record_id {d.record_id} at {', '.join(d.locations)}" for d in store.duplicates
        ]
        raise CollectorError(
            f"the dataset in {data_dir / 'normalized'} has {len(store.load_errors)} unreadable line(s) and"
            f" {len(store.duplicates)} duplicate record id(s); nothing was collected or written."
            " Repair or remove them by hand (scripts/validate_dataset.py lists them), then collect again:\n  "
            + "\n  ".join(problems)
        )
    results: list[CollectorResult] = []

    if "git" in collectors:
        results.append(collect_git(repo, data_dir, repository, store.ids("commit")))
    if "inputs" in collectors:
        inputs = collect_inputs(repo, data_dir, repository)
        results.append(inputs)
        results.append(collect_evidence_logs(repo, data_dir, repository, inputs.records))
    if "docs" in collectors:
        results.append(collect_documentation(repo, data_dir, repository))
    if "tests" in collectors:
        results.append(collect_tests(repo, data_dir, repository, reports_dir))

    produced: dict[str, str] = {}
    for result in results:
        for draft in result.records:
            if draft.record_id in produced:  # same artifact produced twice in one run: report, keep first
                result.errors.append(
                    f"duplicate record produced in this run: {draft.record_id} (also from {produced[draft.record_id]})"
                )
                continue
            produced[draft.record_id] = result.name
            record = draft.to_record()
            previous = store.records.get(draft.record_id)
            if previous is not None:
                record["collected_at"] = previous.get("collected_at")
            store.put(record)

    sync_code_change_authorship(store.records)
    derived = apply_links(store.records)
    scanner = scanner or SensitiveScanner()
    for record in store.records.values():
        record["redaction"] = scanner.scan_record(record)
    summary = store.save()

    by_collector: dict[str, dict[str, int]] = {}
    new_set, updated_set = set(summary.new), set(summary.updated)
    for result in results:
        ids = [d.record_id for d in result.records]
        by_collector[result.name] = {
            "produced": len(ids),
            "new": sum(1 for i in ids if i in new_set),
            "updated": sum(1 for i in ids if i in updated_set),
            "commits_already_known": result.skipped_known,
        }
    errors = [f"[{r.name}] {e}" for r in results for e in r.errors]
    run_log = {
        "run_started_at": started,
        "run_finished_at": utc_now(),
        "tool": f"devtrace-collector/{__version__}",
        "schema_version": SCHEMA_VERSION,
        "collectors": list(collectors),
        "repository": repository.as_dict(),
        "repo_head": head_sha(repo),
        "repo_worktree_dirty": worktree_dirty(repo),
        "records_new": len(summary.new),
        "records_updated": len(summary.updated),
        "records_unchanged": summary.unchanged,
        "derived_links": derived,
        "by_collector": by_collector,
        "errors": errors,
        "notes": [f"[{r.name}] {n}" for r in results for n in r.notes],
    }
    metadata_dir = data_dir / "metadata"
    fs_path(metadata_dir).mkdir(parents=True, exist_ok=True)
    stamp = started.replace(":", "").replace("-", "")
    _write_json(metadata_dir / f"collection-{stamp}.json", run_log)
    dataset_meta = dataset_metadata(store, data_dir, run_log)
    _write_json(metadata_dir / "dataset_metadata.json", dataset_meta)

    validation = validate(data_dir, repo) if run_validation else None
    fs_path(metadata_dir / "collection_summary.md").write_text(
        summary_markdown(run_log, dataset_meta, validation), encoding="utf-8", newline="\n"
    )
    failed = bool(errors) or (validation is not None and validation["status"] != "PASS")
    return RunOutcome(run_log=run_log, validation=validation, exit_code=1 if failed else 0, results=results)


def sync_code_change_authorship(records: dict[str, dict[str, Any]]) -> int:
    """Give every code_change the authorship of its commit record; return how many changed.

    The git collector builds code_change records only for new commits, so without this a change to
    how authorship is determined (DEF-0009) would reach commit records but leave the code_change
    records of earlier commits with the old label.
    """
    changed = 0
    for record in records.values():
        if record.get("record_type") != "code_change":
            continue
        commit = records.get(f"dt:commit:{record['payload'].get('commit_sha')}")
        if commit is not None and record.get("authorship") != commit["authorship"]:
            record["authorship"] = json.loads(json.dumps(commit["authorship"]))
            changed += 1
    return changed


def _write_json(path: Path, data: Any) -> None:
    fs_path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def _dir_size(path: Path) -> int:
    root = fs_path(path)
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) if root.exists() else 0


def dataset_metadata(store: RecordStore, data_dir: Path, run_log: dict[str, Any]) -> dict[str, Any]:
    records = list(store.records.values())
    created = sorted(r["created_at"] for r in records if r.get("created_at"))
    tests = [r for r in records if r["record_type"] == "test_execution"]
    return {
        "generated_at": run_log["run_finished_at"],
        "tool": run_log["tool"],
        "schema_version": SCHEMA_VERSION,
        "repository": run_log["repository"],
        "repo_head_at_collection": run_log["repo_head"],
        "records_total": len(records),
        "records_by_type": dict(sorted(Counter(r["record_type"] for r in records).items())),
        "authorship_modes": dict(sorted(Counter(r["authorship"]["mode"] for r in records).items())),
        "classification": dict(sorted(Counter(r["classification"] for r in records).items())),
        "redaction_status": dict(sorted(Counter(r["redaction"]["status"] for r in records).items())),
        "test_outcomes": dict(sorted(Counter(r["payload"]["outcome"] for r in tests).items())),
        "time_range": {
            "earliest_created_at": created[0] if created else None,
            "latest_created_at": created[-1] if created else None,
        },
        "size_bytes": {"normalized": _dir_size(data_dir / "normalized"), "raw": _dir_size(data_dir / "raw")},
        "note": "All counts are computed from records in normalized/; nothing is entered by hand.",
    }


def summary_markdown(run: dict[str, Any], meta: dict[str, Any], validation: dict[str, Any] | None) -> str:
    lines = [
        "# Collection summary",
        "",
        f"- Run: {run['run_started_at']} -> {run['run_finished_at']} ({run['tool']})",
        f"- Repository: {run['repository']['name']} at `{(run['repo_head'] or 'no HEAD')[:12]}`"
        f"{' (working tree has uncommitted changes)' if run['repo_worktree_dirty'] else ''}",
        f"- Records this run: {run['records_new']} new, {run['records_updated']} updated, "
        f"{run['records_unchanged']} unchanged; {run['derived_links']} derived reverse links",
        f"- Dataset total: {meta['records_total']} records; normalized {meta['size_bytes']['normalized']:,} bytes, "
        f"raw {meta['size_bytes']['raw']:,} bytes",
        f"- Time range: {meta['time_range']['earliest_created_at']} -> {meta['time_range']['latest_created_at']}",
        "",
        "## By collector",
        "",
        "| Collector | Produced | New | Updated | Known commits (diffs skipped) |",
        "|---|---|---|---|---|",
        *[
            f"| {k} | {v['produced']} | {v['new']} | {v['updated']} | {v['commits_already_known']} |"
            for k, v in run["by_collector"].items()
        ],
        "",
        "## Records by type",
        "",
        "| Type | Count |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in meta["records_by_type"].items()],
        "",
        "## Collector errors",
        "",
        *([f"- {e}" for e in run["errors"]] or ["None."]),
        "",
        "## Notes",
        "",
        *([f"- {n}" for n in run["notes"]] or ["None."]),
        "",
    ]
    if validation is not None:
        lines += [
            "## Validation",
            "",
            f"- Status: **{validation['status']}** ({len(validation['errors'])} errors, "
            f"{len(validation['warnings'])} warnings)",
            f"- Redaction status: {validation['redaction_status']}",
            f"- Export allowed: {'yes' if validation['export_allowed'] else 'no'}",
            "",
        ]
    return "\n".join(lines)


def default_data_dir(repo: Path) -> Path:
    from scripts.initialize_project import resolve_data_dir

    return resolve_data_dir(repo, dict(os.environ))
