"""Add reverse links derived from explicit forward links (ADR-0004: no inference).

Forward links are written by collectors from evidence (commit trailers, front matter, test-run
metadata). This pass only mirrors them onto the target record so traceability can be walked in
both directions. Derived links carry evidence ``derived:<forward relation>`` and are recomputed
from scratch on every run, so they never go stale or accumulate.
"""

from __future__ import annotations

from typing import Any

from collector.common import link, record_id

REVERSE = {
    "references_requirement": "referenced_by_commit",
    "references_task": "referenced_by_commit",
    "references_adr": "referenced_by_commit",
    "references_defect": "referenced_by_commit",
    "implements_requirement": "implemented_by_task",
    "part_of_commit": "has_code_change",
    "part_of_run": "has_test_execution",
    "ran_on_commit": "tested_by_run",
    "evidence_for": "has_evidence",
}
DERIVED = "derived:"


def _key(item: dict[str, str]) -> tuple[str, str, str]:
    return item["record_id"], item["relation"], item["evidence"]


def apply_links(records: dict[str, dict[str, Any]]) -> int:
    """Recompute derived links in place. Returns the number of derived links."""
    for record in records.values():
        record["related_records"] = [
            r for r in record.get("related_records", []) if not r["evidence"].startswith(DERIVED)
        ]
    added = 0
    for source_id, record in list(records.items()):
        for forward in list(record["related_records"]):
            target = records.get(forward["record_id"])
            reverse = REVERSE.get(forward["relation"])
            if target is None or reverse is None:
                continue
            target["related_records"].append(link(source_id, reverse, DERIVED + forward["relation"]))
            added += 1
        # A commit whose Defect trailer names a defect is a fix for it (explicit trailer, not inferred).
        if record["record_type"] == "commit":
            for defect in record["payload"]["trailers"].get("Defect", []):
                for ref in record["payload"]["references"]["defect_ids"]:
                    if ref in defect:
                        resolution = records.get(record_id("bug_resolution", ref))
                        if resolution is not None:
                            resolution["related_records"].append(
                                link(source_id, "fixed_by_commit", DERIVED + "commit trailer Defect")
                            )
                            added += 1
    for record in records.values():
        unique = {_key(r): r for r in record["related_records"]}
        record["related_records"] = [unique[k] for k in sorted(unique)]
    return added
