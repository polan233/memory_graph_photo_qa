#!/usr/bin/env python3
"""CLI: backfill the ask retrieval embeddings (graph.db and baseline.db) for a run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.ask.index import ensure_ask_index
from mgx.ask.warm import warm_ask_matrices
from mgx.config import DATA_ROOT
from mgx.pipeline.timings import run_timed


def main() -> int:
    parser = argparse.ArgumentParser(description="Build ask retrieval embeddings for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    root = args.data_root.expanduser().resolve()

    def build() -> dict:
        return {
            "stats": ensure_ask_index(args.run_id, data_root=root),
            "warmed": warm_ask_matrices(args.run_id, data_root=root),
        }

    outcome = run_timed(args.run_id, "ask_index", build, data_root=root)
    stats = outcome["stats"]
    warmed = outcome["warmed"]
    parts = [f"{k}={v}" for k, v in stats.items()]
    parts += [f"warm_{k}={v}" for k, v in warmed.items()]
    print(" ".join(parts) or "no graph.db or baseline.db")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
