"""Append-only study session log and the pure fold that rebuilds state from it."""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

from mgx.ask.answer import ask_answer_model
from mgx.ask.baseline_retrieve import DOMAIN_LIMIT as BASELINE_DOMAIN_LIMIT
from mgx.ask.graph_retrieve import (
    ADDRESS_EDGE_MIN_WEIGHT,
    DOMAIN_LIMIT as GRAPH_DOMAIN_LIMIT,
    SEED_COUNT,
    ask_edge_min_weight,
)
from mgx.ask.plan import ask_plan_model
from mgx.ask.service import retrieval_params
from mgx.baseline.store import read_baseline_meta
from mgx.graph.common import TEXT_EMBED_MODEL
from mgx.photo_io.manifest import load_manifest, run_dir
from mgx.study.rubric import RUBRIC
from mgx.vlm.extractor import ocr_model, vlm_model

PHASES = ("practice", "prompt", "free")
_PARTICIPANT_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}-\d{8}-\d{6}$")
_REPO_ROOT = Path(__file__).resolve().parents[2]
_TURN_OPEN = ("asking", "answered")

_session_locks: dict[str, threading.RLock] = {}
_session_locks_guard = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


PROCESS_STARTED_AT = now_iso()


def sessions_dir(data_root: Path) -> Path:
    return data_root / "study_sessions"


def session_path(session_id: str, data_root: Path) -> Path:
    if _SESSION_ID.fullmatch(session_id) is None:
        raise FileNotFoundError(session_id)
    return sessions_dir(data_root) / f"{session_id}.jsonl"


def session_lock(session_id: str) -> threading.RLock:
    with _session_locks_guard:
        lock = _session_locks.get(session_id)
        if lock is None:
            lock = threading.RLock()
            _session_locks[session_id] = lock
        return lock


def run_ready(run_id: str, data_root: Path) -> bool:
    base = run_dir(run_id, data_root=data_root)
    names = ("run_manifest.json", "graph.db", "baseline.db")
    return all((base / name).is_file() for name in names)


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=_REPO_ROOT, capture_output=True, text=True,
    )
    return result.stdout if result.returncode == 0 else ""


def _mtime_iso(path: Path) -> str | None:
    if not path.is_file():
        return None
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="milliseconds")


def _knowledge_counts(path: Path) -> dict | None:
    if not path.is_file():
        return None
    with sqlite3.connect(path) as conn:
        rows = conn.execute(
            "SELECT knowledge_type, COUNT(*) FROM akb_knowledge GROUP BY knowledge_type"
        ).fetchall()
    return {kind: count for kind, count in rows}


def environment_snapshot(run_id: str, data_root: Path) -> dict:
    manifest = load_manifest(run_id, data_root=data_root)
    base = run_dir(run_id, data_root=data_root)
    graph_db = base / "graph.db"
    baseline_db = base / "baseline.db"
    retrieval = retrieval_params()
    retrieval["seed_count"] = SEED_COUNT
    retrieval["domain_limit"] = {"graph": GRAPH_DOMAIN_LIMIT, "baseline": BASELINE_DOMAIN_LIMIT}
    retrieval["address_edge_min_weight"] = ADDRESS_EDGE_MIN_WEIGHT
    retrieval["edge_min_weight"] = ask_edge_min_weight()
    return {
        "git_commit": _git("rev-parse", "HEAD").strip(),
        "git_dirty": bool(_git("status", "--porcelain").strip()),
        "models": {
            "plan": ask_plan_model(),
            "answer": ask_answer_model(),
            "embedding": TEXT_EMBED_MODEL,
            "vlm": vlm_model(),
            "ocr": ocr_model(),
        },
        "retrieval": retrieval,
        "baseline_meta": read_baseline_meta(baseline_db),
        "run": {
            "photo_count": manifest["photo_count"],
            "graph_knowledge": _knowledge_counts(graph_db),
            "baseline_knowledge": _knowledge_counts(baseline_db),
            "graph_db_mtime": _mtime_iso(graph_db),
            "baseline_db_mtime": _mtime_iso(baseline_db),
        },
    }


def _write_line(path: Path, event: dict, *, exclusive: bool) -> None:
    with path.open("x" if exclusive else "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def create_session(
    run_id: str,
    participant_id: str,
    note: str,
    *,
    phase: str,
    data_root: Path,
    now: datetime | None = None,
) -> str:
    if phase not in PHASES:
        raise ValueError("phase 必须是 practice、prompt 或 free")
    if _PARTICIPANT_ID.fullmatch(participant_id) is None:
        raise ValueError("participant_id 不合法")
    if not run_ready(run_id, data_root):
        raise ValueError("run 未就绪")
    when = now if now is not None else datetime.now()
    session_id = f"{participant_id}-{when.strftime('%Y%m%d-%H%M%S')}"
    path = session_path(session_id, data_root)
    event = {
        "seq": 1,
        "ts": now_iso(),
        "type": "session_created",
        "session_id": session_id,
        "participant_id": participant_id,
        "note": note,
        "phase": phase,
        "run_id": run_id,
        "seed": secrets.randbelow(2**31),
        "rubric": RUBRIC,
        "environment": environment_snapshot(run_id, data_root),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with session_lock(session_id):
        _write_line(path, event, exclusive=True)
    return session_id


def _last_seq(path: Path) -> int:
    last = ""
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                last = line
    return json.loads(last)["seq"] if last else 0


def append_event(session_id: str, type_: str, payload: dict, *, data_root: Path) -> dict:
    path = session_path(session_id, data_root)
    with session_lock(session_id):
        if not path.is_file():
            raise FileNotFoundError(path)
        seq = _last_seq(path) + 1
        body = {key: value for key, value in payload.items() if key not in ("seq", "ts", "type")}
        event = {"seq": seq, "ts": now_iso(), "type": type_, **body}
        _write_line(path, event, exclusive=False)
        return event


def read_events(session_id: str, *, data_root: Path) -> list[dict]:
    path = session_path(session_id, data_root)
    with session_lock(session_id):
        if not path.is_file():
            raise FileNotFoundError(path)
        text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def list_session_ids(data_root: Path) -> list[str]:
    directory = sessions_dir(data_root)
    if not directory.is_dir():
        return []
    return sorted(path.stem for path in directory.glob("*.jsonl"))


def _blank_turn(turn: int, question: str, asked_at: str) -> dict:
    return {
        "turn": turn,
        "question": question,
        "status": "asking",
        "asked_at": asked_at,
        "answer_shown": None,
        "draft": {
            "left": {"upa": None, "upc": None},
            "right": {"upa": None, "upc": None},
            "preference": None,
            "comment": "",
        },
        "ratings": None,
        "skip": None,
        "submitted_at": None,
        "rate_ms": None,
        "error": None,
    }


def _apply_rating(draft: dict, event: dict) -> None:
    field = event["field"]
    if field in ("upa", "upc"):
        draft[event["slot"]][field] = event["value"]
        return
    draft[field] = event["value"]


def _answer_shown(event: dict) -> dict:
    return {key: value for key, value in event.items() if key not in ("seq", "type")}


def fold(events: list[dict]) -> dict:
    # asking 保持原样；进程重启后由 view/questions 在 asked_at < PROCESS_STARTED_AT 时追加 ask_failed。
    state = {
        "session_id": None,
        "participant_id": None,
        "run_id": None,
        "seed": None,
        "note": None,
        "phase": None,
        "created_at": None,
        "status": "created",
        "answer_count": 0,
        "turns": [],
    }
    by_turn: dict[int, dict] = {}
    for event in events:
        kind = event["type"]
        if kind == "session_created":
            state["session_id"] = event["session_id"]
            state["participant_id"] = event["participant_id"]
            state["run_id"] = event["run_id"]
            state["seed"] = event["seed"]
            state["note"] = event["note"]
            state["phase"] = event.get("phase")
            state["created_at"] = event["ts"]
        elif kind == "session_started":
            state["status"] = "started"
        elif kind == "session_ended":
            state["status"] = "ended"
        elif kind == "question_submitted":
            turn = _blank_turn(event["turn"], event["question"], event["ts"])
            state["turns"].append(turn)
            by_turn[event["turn"]] = turn
        elif kind == "answer_shown":
            turn = by_turn[event["turn"]]
            turn["status"] = "answered"
            turn["answer_shown"] = _answer_shown(event)
            state["answer_count"] += 1
        elif kind == "ask_failed":
            turn = by_turn[event["turn"]]
            turn["status"] = "failed"
            turn["error"] = event["error"]
        elif kind == "rating_changed":
            _apply_rating(by_turn[event["turn"]]["draft"], event)
        elif kind == "turn_submitted":
            turn = by_turn[event["turn"]]
            turn["status"] = "submitted"
            turn["ratings"] = event["ratings"]
            turn["rate_ms"] = event["rate_ms"]
            turn["submitted_at"] = event["ts"]
        elif kind == "turn_skipped":
            turn = by_turn[event["turn"]]
            turn["status"] = "skipped"
            turn["skip"] = {"reason": event["reason"], "note": event["note"]}
            turn["submitted_at"] = event["ts"]
    return state


def current_turn(state: dict) -> dict | None:
    found = None
    for turn in state["turns"]:
        if turn["status"] in _TURN_OPEN:
            found = turn
    return found
