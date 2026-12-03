#!/usr/bin/env python3
"""CLI: consolidation + triple pattern mining + baseline mining on a run's graph.db."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.mining.orchestrator import run_mining
from mgx.pipeline.timings import run_timed


def main() -> int:
    parser = argparse.ArgumentParser(description="Run knowledge mining for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--graph-db", type=Path, default=None, help="override graph.db path")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    result = run_timed(
        args.run_id,
        "knowledge_mining",
        lambda: run_mining(args.run_id, graph_db_path=args.graph_db, data_root=args.data_root),
        data_root=args.data_root,
    )
    report = Path(result["graph_db"]).parent / "reports" / "mining.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(
        f"run_id={args.run_id} pattern_count={result['pattern_count']} "
        f"baseline_count={result['baseline_count']} consolidation={result['consolidation']} report={report}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
