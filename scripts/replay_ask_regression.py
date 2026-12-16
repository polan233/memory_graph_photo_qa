#!/usr/bin/env python3
"""Replay actual study questions with their recorded plans for ask regression comparisons."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.plan import query_texts
from mgx.ask.service import _panel, retrieval_params
from mgx.concurrency import thread_map
from mgx.config import DATA_ROOT
from mgx.photo_io.manifest import run_dir
from mgx.study.store import read_events


def read_completed_turns(path: Path) -> tuple[set[int], bool]:
    statuses: dict[int, bool] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    partial_tail = False
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            if index == len(lines) - 1:
                partial_tail = True
                break
            raise
        methods = record.get("methods") or {}
        complete = all(
            isinstance(methods.get(method), dict) and "error" in methods[method]
            for method in ("graph", "baseline")
        )
        statuses[int(record["turn"])] = complete and all(
            methods[method]["error"] is None for method in ("graph", "baseline")
        )
    return {turn for turn, success in statuses.items() if success}, partial_tail


def discard_partial_tail(path: Path) -> None:
    valid = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            json.loads(line)
        except json.JSONDecodeError:
            break
        valid.append(line)
    path.write_text("\n".join(valid) + ("\n" if valid else ""), encoding="utf-8")


def session_turns(session_id: str, *, data_root: Path) -> tuple[str, list[dict]]:
    events = read_events(session_id, data_root=data_root)
    created = next(event for event in events if event["type"] == "session_created")
    questions = {event["turn"]: event["question"] for event in events if event["type"] == "question_submitted"}
    turns = []
    for event in events:
        if event["type"] != "answer_shown":
            continue
        turn = int(event["turn"])
        turns.append({"turn": turn, "question": questions[turn], "plan": event["plan"]})
    return created["run_id"], sorted(turns, key=lambda item: item["turn"])


def replay_session(
    session_id: str,
    *,
    label: str,
    data_root: Path,
    output_dir: Path,
    limit: int | None = None,
    selected_turns: set[int] | None = None,
    resume: bool = False,
) -> Path:
    run_id, turns = session_turns(session_id, data_root=data_root)
    if selected_turns:
        turns = [item for item in turns if item["turn"] in selected_turns]
    if limit is not None:
        turns = turns[:limit]
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{label}-{session_id}.jsonl"
    completed = set()
    if resume and path.is_file():
        completed, partial_tail = read_completed_turns(path)
        if partial_tail:
            discard_partial_tail(path)
    elif path.exists():
        raise FileExistsError(f"{path} exists; pass --resume to continue it")
    turns = [item for item in turns if item["turn"] not in completed]
    if not turns:
        print(f"{session_id}: complete at {path}", flush=True)
        return path

    rdir = run_dir(run_id, data_root=data_root)
    index_stats = ensure_ask_index(run_id, data_root=data_root)
    print(f"{session_id}: run={run_id}, index={index_stats}, remaining={len(turns)}", flush=True)
    with path.open("a", encoding="utf-8") as fh:
        for item in turns:
            started = time.perf_counter()
            plan = item["plan"]
            qvec = embed_unique(query_texts(plan))
            panels = thread_map(
                lambda method: _panel(
                    method, run_id, rdir, item["question"], plan, qvec, None,
                ),
                ["graph", "baseline"],
                workers=2,
            )
            record = {
                "label": label,
                "session_id": session_id,
                "run_id": run_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "wall_ms": round((time.perf_counter() - started) * 1000),
                "retrieval": retrieval_params(),
                **item,
                "methods": {panel["method"]: panel for panel in panels},
            }
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            summary = {
                method: {
                    "photos": len(panel["photos"]),
                    "error": panel["error"],
                    "ms": sum(panel["timings"].values()),
                }
                for method, panel in record["methods"].items()
            }
            print(f"{session_id} turn={item['turn']}: {summary}", flush=True)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", action="append", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "outputs" / "ask_regression")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--turn", action="append", type=int)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    for session_id in args.session:
        replay_session(
            session_id,
            label=args.label,
            data_root=args.data_root,
            output_dir=args.output_dir,
            limit=args.limit,
            selected_turns=set(args.turn or []),
            resume=args.resume,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
