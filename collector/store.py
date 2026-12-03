"""JSONL record store: one file per record type under ``<data_dir>/normalized/``.

Records are keyed by their deterministic ``record_id``, so re-collecting the same artifact
updates the existing record instead of adding a duplicate. ``collected_at`` is the time the
current content was first captured: it changes only when the record's content changes.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from collector.common import canonical_json, fs_path, sha256_text, utc_now

NORMALIZED = "normalized"
# Fields excluded from the change fingerprint: bookkeeping set by the store itself.
_VOLATILE = ("collected_at",)


def fingerprint(record: dict[str, Any]) -> str:
    return sha256_text(canonical_json({k: v for k, v in record.items() if k not in _VOLATILE}))


@dataclass
class Duplicate:
    record_id: str
    locations: list[str]


@dataclass
class UpsertSummary:
    new: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: int = 0


class RecordStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.dir = data_dir / NORMALIZED
        self.records: dict[str, dict[str, Any]] = {}
        self.duplicates: list[Duplicate] = []
        self.load_errors: list[str] = []
        self._loaded_fingerprints: dict[str, str] = {}
        self._loaded_collected_at: dict[str, str | None] = {}

    # -- loading -------------------------------------------------------------------------

    def load(self) -> RecordStore:
        seen: dict[str, list[str]] = {}
        if fs_path(self.dir).exists():
            for path in sorted(self.dir.glob("*.jsonl")):
                for line_no, line in enumerate(fs_path(path).read_text(encoding="utf-8").splitlines(), start=1):
                    if not line.strip():
                        continue
                    where = f"{path.name}:{line_no}"
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError as exc:
                        self.load_errors.append(f"{where}: invalid JSON ({exc.msg})")
                        continue
                    rid = record.get("record_id") if isinstance(record, dict) else None
                    if not isinstance(rid, str):
                        self.load_errors.append(f"{where}: record without record_id")
                        continue
                    seen.setdefault(rid, []).append(where)
                    self.records.setdefault(rid, record)  # first occurrence wins; duplicates reported
        self.duplicates = [Duplicate(rid, locs) for rid, locs in seen.items() if len(locs) > 1]
        self._remember_loaded()
        return self

    def ids(self, record_type: str | None = None) -> set[str]:
        if record_type is None:
            return set(self.records)
        return {rid for rid, rec in self.records.items() if rec.get("record_type") == record_type}

    # -- writing -------------------------------------------------------------------------

    def put(self, record: dict[str, Any]) -> None:
        """Stage a record (replacing any staged/loaded record with the same id)."""
        self.records[record["record_id"]] = record

    def save(self) -> UpsertSummary:
        """Finalize collected_at for changed records and rewrite the JSONL files."""
        summary = UpsertSummary()
        now = utc_now()
        by_type: dict[str, list[dict[str, Any]]] = {}
        for rid in sorted(self.records):
            record = self.records[rid]
            old = self._loaded_fingerprints.get(rid)
            new_fp = fingerprint(record)
            if old is None:
                record["collected_at"] = record.get("collected_at") or now
                summary.new.append(rid)
            elif old != new_fp:
                record["collected_at"] = now
                summary.updated.append(rid)
            else:
                record["collected_at"] = self._loaded_collected_at.get(rid) or record.get("collected_at") or now
                summary.unchanged += 1
            by_type.setdefault(record["record_type"], []).append(record)

        fs_path(self.dir).mkdir(parents=True, exist_ok=True)
        for rtype, records in by_type.items():
            _atomic_write(self.dir / f"{rtype}.jsonl", "".join(canonical_json(r) + "\n" for r in records))
        self._remember_loaded()
        self.duplicates = []
        return summary

    def _remember_loaded(self) -> None:
        self._loaded_fingerprints = {rid: fingerprint(rec) for rid, rec in self.records.items()}
        self._loaded_collected_at = {rid: rec.get("collected_at") for rid, rec in self.records.items()}


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    fs_path(tmp).write_text(text, encoding="utf-8", newline="\n")
    os.replace(fs_path(tmp), fs_path(path))
