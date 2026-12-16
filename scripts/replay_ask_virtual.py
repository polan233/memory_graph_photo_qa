#!/usr/bin/env python3
"""Run known-answer time/location questions against the local mydtest photo run."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.ask.baseline_retrieve import baseline_domains
from mgx.ask.graph_retrieve import graph_domains
from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.plan import parse_plan, query_texts
from mgx.ask.service import _panel
from mgx.baseline.store import connect_baseline_db
from mgx.config import DATA_ROOT
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir
from mgx.retrieve.nl import cross_select_photos

RUN_ID = "9d3c14b7-0fc7-4a81-a559-9265d1df2a45"
CASES = [
    {
        "name": "exact_day_49",
        "question": "2025年1月27日我干了什么？",
        "raw": {"main_query": "2025年1月27日拍摄的活动和事件", "time_range": {"start": "2025-01-27", "end": "2025-01-27"}},
        "sql": "SELECT id FROM photos WHERE substr(exif_time,1,10)='2025-01-27'",
        "mode": "equals",
    },
    {
        "name": "month_126",
        "question": "2025年1月我干了什么？",
        "raw": {"main_query": "2025年1月拍摄的活动和事件", "time_range": {"start": "2025-01-01", "end": "2025-01-31"}},
        "sql": "SELECT id FROM photos WHERE exif_time >= '2025-01-01' AND exif_time < '2025-02-01'",
        "mode": "equals",
    },
    {
        "name": "location_kunming_236",
        "question": "我在昆明做了什么？",
        "raw": {"main_query": "在昆明拍摄的活动和事件", "fields": {"location": "昆明"}},
        "sql": "SELECT id FROM photos WHERE address_full LIKE '%昆明%'",
        "mode": "equals",
    },
    {
        "name": "exact_day_and_location_49",
        "question": "2025年1月27日我在昆明干了什么？",
        "raw": {
            "main_query": "2025年1月27日在昆明拍摄的活动和事件",
            "fields": {"location": "昆明"},
            "time_range": {"start": "2025-01-27", "end": "2025-01-27"},
        },
        "sql": "SELECT id FROM photos WHERE substr(exif_time,1,10)='2025-01-27' AND address_full LIKE '%昆明%'",
        "mode": "equals",
    },
    {
        "name": "date_without_photos",
        "question": "2024年3月1日我干了什么？",
        "raw": {"main_query": "2024年3月1日拍摄的活动和事件", "time_range": {"start": "2024-03-01", "end": "2024-03-01"}},
        "sql": "SELECT id FROM photos WHERE substr(exif_time,1,10)='2024-03-01'",
        "mode": "equals",
    },
    {
        "name": "object_without_time_or_location",
        "question": "我拍过电影票吗？",
        "raw": {"main_query": "拍摄电影票的照片", "paraphrases": ["电影票根", "影院票据"], "fields": {"objects": ["电影票"]}},
        "expected": [658],
        "mode": "includes",
    },
]


def legacy_seed_ids(method: str, db_path: Path, plan: dict, qvec: dict) -> list[int]:
    if method == "graph":
        conn = connect_graph_db(db_path)
        try:
            hits = graph_domains(conn, plan, qvec)
        finally:
            conn.close()
    else:
        conn = connect_baseline_db(db_path)
        try:
            hits = baseline_domains(conn, plan, qvec)
        finally:
            conn.close()
    return cross_select_photos(hits, nl_key="main", limit=8)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="optimized")
    parser.add_argument("--batch-size", type=int, default=24)
    parser.add_argument("--case", action="append", choices=[case["name"] for case in CASES])
    parser.add_argument("--stub", action="store_true")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs" / "ask_regression")
    args = parser.parse_args()
    os.environ["MGX_ASK_PHOTO_BATCH_SIZE"] = str(args.batch_size)
    rdir = run_dir(RUN_ID, data_root=args.data_root)
    ensure_ask_index(RUN_ID, data_root=args.data_root)
    run_conn = sqlite3.connect(rdir / "run.db")
    selected_cases = [case for case in CASES if not args.case or case["name"] in args.case]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.output_dir / f"virtual-{args.label}-batch{args.batch_size}.jsonl"

    def stub(prompt, images):
        return "汇总" if "分批检索结果" in prompt else "部分证据"

    with out_path.open("w", encoding="utf-8") as fh:
        for case in selected_cases:
            question = case["question"]
            plan = parse_plan(case["raw"], question)
            expected = set(case.get("expected") or [row[0] for row in run_conn.execute(case["sql"])])
            qvec = embed_unique(query_texts(plan))
            methods = {}
            for method in ("graph", "baseline"):
                db_path = rdir / ("graph.db" if method == "graph" else "baseline.db")
                legacy = legacy_seed_ids(method, db_path, plan, qvec)
                panel = _panel(method, RUN_ID, rdir, question, plan, qvec, stub if args.stub else None)
                ids = [photo["photo_id"] for photo in panel["photos"]]
                batched = [pid for batch in panel.get("prompt_batches", []) for pid in batch]
                methods[method] = {
                    **panel,
                    "legacy_seed_photo_ids": legacy,
                    "legacy_missing_expected": sorted(expected - set(legacy)),
                    "missing_expected": sorted(expected - set(ids)),
                    "outside_expected": sorted(set(ids) - expected) if case["mode"] == "equals" else [],
                    "all_candidates_batched": ids == batched and len(batched) == len(set(batched)),
                }
            record = {**case, "run_id": RUN_ID, "batch_size": args.batch_size,
                      "expected_photo_ids": sorted(expected), "methods": methods}
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            print(case["name"], {
                method: {
                    "expected": len(expected), "photos": len(data["photos"]),
                    "missing": len(data["missing_expected"]), "outside": len(data["outside_expected"]),
                    "batches": data.get("prompt_batch_count"), "complete": data["all_candidates_batched"],
                    "error": data["error"],
                }
                for method, data in methods.items()
            }, flush=True)
    run_conn.close()
    print(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
