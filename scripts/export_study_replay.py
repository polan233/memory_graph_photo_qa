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
from mgx.study.knowledge_replay import build_replay_data as build_knowledge_data
from mgx.study.knowledge_replay import export_summary as knowledge_summary
from mgx.study.knowledge_replay import load_states as load_knowledge_states
from mgx.study.knowledge_replay import write_replay as write_knowledge_replay
from mgx.study.qa_replay import build_replay_data, export_summary, load_states, write_replay


def main() -> int:
    parser = argparse.ArgumentParser(description="Export an offline replay HTML for one participant")
    parser.add_argument("--participant", required=True)
    parser.add_argument("--mode", required=True, choices=("participant", "researcher"))
    parser.add_argument("--kind", choices=("qa", "knowledge"), default="qa")
    parser.add_argument("--include-practice", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    if args.kind == "knowledge":
        states = load_knowledge_states(args.participant, data_root=args.data_root)
        if not states:
            print(f"没有参与者 {args.participant} 的知识打分", file=sys.stderr)
            return 1
        path = write_knowledge_replay(
            args.participant, mode=args.mode, data_root=args.data_root, out=args.out,
        )
        data = build_knowledge_data(states, mode=args.mode)
        print(f"{path}  {knowledge_summary(data)}")
        return 0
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
