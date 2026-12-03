#!/usr/bin/env python3
"""Compute RQ3 comparison metrics and graph-association stats from study logs."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.study.rq3 import analyze, format_summary, summarize, write_reports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线计算 RQ3 对比指标与图谱联想统计")
    parser.add_argument("--participant", action="append", default=[], help="只保留这些参与者，可重复")
    parser.add_argument("--include-practice", action="store_true", help="纳入练习 session")
    parser.add_argument("--codes", type=Path, help="题型编码 CSV：session_id,turn,type[,coder]")
    parser.add_argument("--out-dir", type=Path, help="默认 <data-root>/study_exports")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args(argv)
    data_root = args.data_root.expanduser().resolve()
    questions, associations, practice_skipped = analyze(
        data_root,
        participants=args.participant,
        include_practice=args.include_practice,
        codes_path=args.codes,
    )
    out_dir = args.out_dir or (data_root / "study_exports")
    questions_path, associations_path = write_reports(questions, associations, out_dir)
    stats = summarize(questions, associations, practice_skipped=practice_skipped)
    sys.stdout.write(format_summary(stats))
    print(questions_path)
    print(associations_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
