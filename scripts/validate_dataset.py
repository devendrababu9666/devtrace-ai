"""Validate the collected dataset and write reports to <data-dir>/validation/.

    python scripts/validate_dataset.py [--repo PATH] [--data-dir PATH]

Writes validation_report.json, validation_report.md, duplicate_report.json and
security_report.json. Exit code 1 if any validation error is found.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector.common import repo_root  # noqa: E402
from collector.validator import validate  # noqa: E402
from scripts.initialize_project import resolve_data_dir  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--data-dir", type=Path, default=None)
    opts = parser.parse_args(argv)
    repo = repo_root(opts.repo)
    data_dir = (opts.data_dir or resolve_data_dir(repo, dict(os.environ))).resolve()
    report = validate(data_dir, repo)
    print(
        f"validation: {report['status']} - {report['records_total']} records, {len(report['errors'])} errors, "
        f"{len(report['warnings'])} warnings; redaction {report['redaction_status']}"
    )
    for err in report["errors"][:20]:
        print(f"  {err['check']}: {err['record_id']} {err['message']}", file=sys.stderr)
    for warn in report["warnings"][:20]:
        print(f"  WARNING {warn['check']}: {warn['record_id']} {warn['message']}")
    print(f"reports: {data_dir / 'validation'}")
    return 1 if report["status"] != "PASS" else 0


if __name__ == "__main__":
    sys.exit(main())
