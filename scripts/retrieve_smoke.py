#!/usr/bin/env python3
"""CLI smoke: run a few NL queries against a run's graph.db."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.photo_io.manifest import run_dir
from mgx.retrieve.nl import retrieve_photos_by_nl

DEFAULT_QUERIES = [
    "喝咖啡",
    "户外活动",
    "和家人一起",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="NL retrieve smoke for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--graph-db", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument(
        "--query",
        action="append",
        dest="queries",
        help="NL query (repeatable); defaults to 3 built-in queries",
    )
    args = parser.parse_args()
    queries = args.queries or list(DEFAULT_QUERIES)

    smoke: dict = {"run_id": args.run_id, "queries": []}
    for q in queries:
        out = retrieve_photos_by_nl(
            args.run_id,
            nl_description=q,
            limit=args.limit,
            data_root=args.data_root,
            graph_db_path=args.graph_db,
        )
        smoke["queries"].append(
            {
                "nl_description": q,
                "result_count": len(out.get("results") or []),
                "results": out.get("results") or [],
                "error": out.get("error"),
            }
        )

    base = run_dir(args.run_id, data_root=args.data_root)
    report = base / "reports" / "retrieve_smoke.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(smoke, ensure_ascii=False, indent=2), encoding="utf-8")

    nonempty = sum(1 for item in smoke["queries"] if item["result_count"] > 0)
    print(
        f"run_id={args.run_id} queries={len(queries)} nonempty={nonempty} report={report}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
