#!/usr/bin/env python3
"""Export one participant's QA replay as a single offline HTML file."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.study.qa_replay import build_replay_data, export_summary, load_states, write_replay


def main() -> int:
    parser = argparse.ArgumentParser(description="Export an offline QA replay HTML for one participant")
    parser.add_argument("--participant", required=True)
    parser.add_argument("--mode", required=True, choices=("participant", "researcher"))
    parser.add_argument("--include-practice", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    states = load_states(args.participant, data_root=args.data_root)
    if not states:
        print(f"没有参与者 {args.participant} 的 session", file=sys.stderr)
        return 1
    path = write_replay(
        args.participant,
        mode=args.mode,
        data_root=args.data_root,
        include_practice=args.include_practice,
        out=args.out,
    )
    data = build_replay_data(
        args.participant,
        mode=args.mode,
        data_root=args.data_root,
        include_practice=args.include_practice,
        states=states,
    )
    print(f"{path}  {export_summary(states, data, include_practice=args.include_practice)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
