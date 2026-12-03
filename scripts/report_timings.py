#!/usr/bin/env python3
"""Print the latest timing of each pipeline stage for a run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.pipeline.timings import format_report, load_timings


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the latest pipeline stage timings for a run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    sys.stdout.write(format_report(load_timings(args.run_id, data_root=args.data_root)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
