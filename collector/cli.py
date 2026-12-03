"""Shared command-line handling for the scripts/collect_*.py entry points."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from collector.common import CollectorError, repo_root
from collector.pipeline import ALL_COLLECTORS, default_data_dir, run_collection

MAX_LISTED_ISSUES = 20


def build_parser(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="git repository to collect from (default: this repository)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="dataset output folder (default: $DEVTRACE_DATA_DIR or ../engineering-data)",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=None,
        help="folder searched for JUnit XML reports (default: <repo>/reports)",
    )
    parser.add_argument("--no-validate", action="store_true", help="skip validation after collecting")
    return parser


def main(collectors: tuple[str, ...], description: str, argv: list[str] | None = None) -> int:
    opts = build_parser(description).parse_args(argv)
    try:
        repo = repo_root(opts.repo)
        data_dir = (opts.data_dir or default_data_dir(repo)).resolve()
        outcome = run_collection(repo, data_dir, collectors, opts.reports_dir, not opts.no_validate)
    except (CollectorError, ValueError) as exc:
        print(f"collection failed: {exc}", file=sys.stderr)
        return 2
    run = outcome.run_log
    print(f"collected into {data_dir}")
    for name, stats in run["by_collector"].items():
        print(
            f"  {name:20} produced={stats['produced']:5} new={stats['new']:5} updated={stats['updated']:5}"
            f" known_commits={stats['commits_already_known']}"
        )
    print(f"  totals: new={run['records_new']} updated={run['records_updated']} unchanged={run['records_unchanged']}")
    for error in run["errors"]:
        print(f"  ERROR {error}", file=sys.stderr)
    if outcome.validation is not None:
        v = outcome.validation
        print(
            f"validation: {v['status']} ({len(v['errors'])} errors, {len(v['warnings'])} warnings); "
            f"redaction {v['redaction_status']}"
        )
        issues = [("ERROR", i) for i in v["errors"]] + [("WARNING", i) for i in v["warnings"]]
        for label, issue in issues[:MAX_LISTED_ISSUES]:
            print(f"  {label} {issue['check']}: {issue['record_id'] or ''} {issue['message']}".rstrip())
        if len(issues) > MAX_LISTED_ISSUES:
            print(f"  ... {len(issues) - MAX_LISTED_ISSUES} more in validation/validation_report.md")
    return outcome.exit_code


def run_all(argv: list[str] | None = None) -> int:
    return main(ALL_COLLECTORS, "Run every collector, then generate metadata, validate and summarise.", argv)
