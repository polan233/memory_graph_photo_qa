#!/usr/bin/env python3
"""CLI: run the OmniQuery baseline for an existing run and write baseline.db."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.baseline.runner import run_omniquery_baseline
from mgx.config import DATA_ROOT
from mgx.llm import QwenEngine, invoke_engine_json, topic_text_model
from mgx.pipeline.timings import run_timed


def main() -> int:
    parser = argparse.ArgumentParser(description="Run OmniQuery baseline for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--info-only", action="store_true")
    parser.add_argument("--limit", type=int, default=None, help="only process the first N photos by id")
    args = parser.parse_args()

    engines: dict[str, QwenEngine] = {}

    def engine(model_name: str) -> QwenEngine:
        if model_name not in engines:
            engines[model_name] = QwenEngine(model_name=model_name)
        return engines[model_name]

    text_model = topic_text_model()

    def invoke_text(prompt):
        return invoke_engine_json(engine(text_model), prompt)

    result = run_timed(
        args.run_id,
        "omniquery_baseline",
        lambda: run_omniquery_baseline(
            args.run_id,
            data_root=args.data_root,
            info_only=args.info_only,
            invoke_text=invoke_text,
            limit=args.limit,
        ),
        data_root=args.data_root,
    )
    print(
        f"run_id={result['run_id']} photos={result['photo_count']} contexts={result['context_count']} "
        f"knowledge={result['knowledge_count']} baseline_db={result['db_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
