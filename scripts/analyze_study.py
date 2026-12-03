#!/usr/bin/env python3
"""Analyze single-blind study ratings and write a Markdown report."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.study.analysis import AnalysisError, run_analysis


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="分析单盲用户实验的评分")
    parser.add_argument("--ratings", type=Path, required=True)
    parser.add_argument("--knowledge", type=Path)
    parser.add_argument("--codes", type=Path)
    parser.add_argument("--rq3", type=Path)
    parser.add_argument("--primary-coder")
    parser.add_argument("--out-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        path = run_analysis(
            args.ratings,
            args.out_dir or (DATA_ROOT / "study_exports" / "analysis"),
            knowledge_path=args.knowledge,
            codes_path=args.codes,
            rq3_path=args.rq3,
            primary_coder=args.primary_coder,
        )
    except AnalysisError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
