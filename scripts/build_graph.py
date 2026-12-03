#!/usr/bin/env python3
"""CLI: build graph.db (with object_edge) for an existing run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.graph.repository import build_graph_for_run
from mgx.pipeline.timings import run_timed


def main() -> int:
    parser = argparse.ArgumentParser(description="Build explorer graph for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()

    result = run_timed(
        args.run_id,
        "build_graph",
        lambda: build_graph_for_run(args.run_id, data_root=args.data_root),
        data_root=args.data_root,
    )
    print(
        f"run_id={result['run_id']} nodes={result['node_count']} edges={result['edge_count']} "
        f"object_edges={result['object_edge_count']} graph_db={result['db_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
