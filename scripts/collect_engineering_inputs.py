"""Collect engineering-inputs/ (requirements, ADRs, tasks, defects, evidence logs) and documentation.

python scripts/collect_engineering_inputs.py [--repo PATH] [--data-dir PATH] [--reports-dir PATH] [--no-validate]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collector.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(("inputs", "docs"), __doc__.splitlines()[0]))
