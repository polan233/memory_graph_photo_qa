#!/usr/bin/env python3
"""CLI: scan photos, create run, ingest into run.db."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT, DEFAULT_PHOTO_DIR
from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run
from mgx.photo_io.scan import scan_photos
from mgx.pipeline.timings import run_timed


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest local photos into an mgx run")
    parser.add_argument("--photo-dir", type=Path, default=None, help="Directory to scan")
    parser.add_argument("--photo-list", type=Path, default=None, help="Text/JSON path list")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()

    photo_dir = args.photo_dir
    if photo_dir is None and args.photo_list is None:
        photo_dir = DEFAULT_PHOTO_DIR

    paths = scan_photos(
        photo_dir=photo_dir,
        photo_list=args.photo_list,
        limit=args.limit,
        seed=args.seed,
    )
    if not paths:
        print("No photos found.", file=sys.stderr)
        return 1

    run_id = create_run(paths, data_root=args.data_root)
    result = run_timed(
        run_id,
        "ingest",
        lambda: ingest_run(run_id, data_root=args.data_root),
        data_root=args.data_root,
    )
    print(f"run_id={run_id} photo_count={result['photo_count']} run_db={result['run_db']}")
    if result.get("duplicate_count", 0):
        print(f"duplicate_count={result['duplicate_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
