"""Run every collector (git, engineering inputs, documentation, tests), then write dataset
metadata, validate all records and write a collection summary.

    python scripts/collect_all.py [--repo PATH] [--data-dir PATH] [--reports-dir PATH] [--no-validate]

Incremental: records are keyed by deterministic ids, so re-running adds only what is new or changed.
Exit code 0 = all collectors succeeded and validation passed; 1 = errors (see output and
<data-dir>/metadata/collection_summary.md); 2 = could not start.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector.cli import run_all  # noqa: E402

if __name__ == "__main__":
    sys.exit(run_all())
