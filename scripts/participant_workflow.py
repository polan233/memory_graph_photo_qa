#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.config import DATA_ROOT
from mgx.participant_local import workflow


def _print(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the local MGX participant workflow")
    parser.add_argument("--participant-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    sub = parser.add_subparsers(dest="command", required=True)
    doctor_parser = sub.add_parser("doctor")
    doctor_parser.add_argument("--skip-probes", action="store_true")
    sub.add_parser("authorize-processing").add_argument("--yes", action="store_true", required=True)
    sub.add_parser("run").add_argument("--resume", action="store_true")
    session = sub.add_parser("session")
    session_sub = session.add_subparsers(dest="session_command", required=True)
    session_sub.add_parser("create").add_argument("--port", type=int, default=5050)
    export = sub.add_parser("export")
    export_sub = export.add_subparsers(dest="export_command", required=True)
    export_sub.add_parser("build")
    export_sub.add_parser("verify")
    cleanup = sub.add_parser("cleanup")
    cleanup.add_argument("--dry-run", action="store_true")
    cleanup.add_argument("--researcher-confirmed", action="store_true")
    cleanup.add_argument("--yes", action="store_true")
    photos = sub.add_parser("photos")
    photos_sub = photos.add_subparsers(dest="photos_command", required=True)
    discover = photos_sub.add_parser("discover")
    discover.add_argument("--root", type=Path, action="append")
    index = photos_sub.add_parser("index")
    index.add_argument("--root", type=Path, action="append")
    photos_sub.add_parser("recommend")
    confirm = photos_sub.add_parser("confirm")
    confirm.add_argument("--start", required=True)
    confirm.add_argument("--end", required=True)
    confirm.add_argument("--supplement", action="store_true")
    exclude = photos_sub.add_parser("exclude")
    exclude.add_argument("--id", type=int, required=True)
    photos_sub.add_parser("prepare")
    args = parser.parse_args(argv)
    data_root = args.data_root.expanduser().resolve()
    try:
        if args.command == "doctor":
            result = workflow.doctor(args.participant_id, data_root=data_root, probe=not args.skip_probes)
        elif args.command == "authorize-processing":
            result = workflow.authorize_processing(args.participant_id, data_root=data_root)
        elif args.command == "run":
            result = workflow.run_pipeline(args.participant_id, data_root=data_root, resume=args.resume)
        elif args.command == "session":
            result = workflow.create_study_session(args.participant_id, data_root=data_root, port=args.port)
        elif args.command == "export":
            if args.export_command == "build":
                from mgx.study.participant_export import build_participant_export
                result = {"export": str(build_participant_export(args.participant_id, data_root=data_root))}
            else:
                result = workflow.verify_export(args.participant_id, data_root=data_root)
        elif args.command == "cleanup":
            result = workflow.cleanup(
                args.participant_id, data_root=data_root,
                dry_run=args.dry_run or not args.yes,
                confirmed=args.researcher_confirmed,
            )
        elif args.photos_command == "discover":
            roots = args.root or workflow.discover_locations()
            state = workflow._state(args.participant_id, data_root)
            state["approved_roots"] = [str(path.expanduser().resolve()) for path in roots]
            workflow._save_state(args.participant_id, data_root, state)
            result = {"roots": state["approved_roots"]}
        elif args.photos_command == "index":
            roots = args.root
            if not roots:
                state = workflow._state(args.participant_id, data_root)
                roots = [Path(path) for path in state.get("approved_roots", [])]
            if not roots:
                raise ValueError("photo roots required")
            result = workflow.index_photos(args.participant_id, roots, data_root=data_root)
        elif args.photos_command == "recommend":
            rows = workflow._index_rows(args.participant_id, data_root)
            result = {"windows": workflow.recommend_windows(rows)}
            workflow._write_json(workflow._base(args.participant_id, data_root) / "recommendations.json", result)
        elif args.photos_command == "confirm":
            result = workflow.confirm_selection(
                args.participant_id, args.start, args.end,
                data_root=data_root, supplement=args.supplement,
            )
        elif args.photos_command == "exclude":
            result = workflow.exclude_photo(args.participant_id, args.id, data_root=data_root)
        elif args.photos_command == "prepare":
            result = workflow.prepare_selection(args.participant_id, data_root=data_root)
        else:
            raise ValueError("unknown command")
        _print(result)
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "type": type(exc).__name__}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
