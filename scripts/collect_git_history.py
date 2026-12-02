"""Collect commits and per-file code changes from git into the dataset.

python scripts/collect_git_history.py [--repo PATH] [--data-dir PATH] [--reports-dir PATH] [--no-validate]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(("git",), __doc__.splitlines()[0]))
