#!/usr/bin/env python3
"""List pattern title/summary rows that contain internal wording. Read-only."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.mining.knowledge.plain_text import count_half_year_patterns, find_pattern_hits
from mgx.photo_io.manifest import run_dir


def _connect_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List pattern texts that contain internal wording")
    parser.add_argument("--run-id")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--graph-db", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.graph_db is not None:
        path = args.graph_db
    elif args.run_id:
        path = run_dir(args.run_id, data_root=args.data_root) / "graph.db"
    else:
        parser.error("pass --run-id or --graph-db")
    if not path.is_file():
        print(f"graph.db not found: {path}", file=sys.stderr)
        return 1
    conn = _connect_readonly(path)
    try:
        pattern_count = conn.execute(
            "SELECT COUNT(*) FROM akb_knowledge WHERE knowledge_type='pattern'"
        ).fetchone()[0]
        hits = find_pattern_hits(conn)
        half_year_count = count_half_year_patterns(conn)
    finally:
        conn.close()
    print(f"run_id={args.run_id or '-'}")
    print(f"pattern_count={pattern_count}")
    print(f"hit_count={len(hits)}")
    print(f"half_year_count={half_year_count}")
    for hit in hits:
        print(f"id={hit['id']}")
        print(f"terms={','.join(hit['terms'])}")
        print(f"title={hit['title']}")
        print(f"summary={hit['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
