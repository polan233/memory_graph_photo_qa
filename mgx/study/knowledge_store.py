"""Append-only knowledge-rating log and the pure fold that rebuilds it."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from datetime import datetime, timedelta
from pathlib import Path

from mgx.study import store
from mgx.study.knowledge_sample import sample_knowledge
from mgx.study.rubric import RUBRIC

_PARTICIPANT_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}-\d{8}-\d{6}$")

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def now_iso() -> str:
    return store.now_iso()


def sessions_dir(data_root: Path) -> Path:
    return Path(data_root) / "knowledge_sessions"


def session_path(session_id: str, data_root: Path) -> Path:
    if _SESSION_ID.fullmatch(session_id) is None:
        raise FileNotFoundError(session_id)
    return sessions_dir(data_root) / f"{session_id}.jsonl"


def session_lock(session_id: str) -> threading.RLock:
    with _locks_guard:
        lock = _locks.get(session_id)
        if lock is None:
            lock = threading.RLock()
            _locks[session_id] = lock
        return lock


def participant_ok(participant_id: str) -> bool:
    return _PARTICIPANT_ID.fullmatch(participant_id) is not None


def open_qa_session_ids(data_root: Path, participant_id: str, run_id: str) -> list[str]:
    found = []
    for session_id in store.list_session_ids(data_root):
        events = store.read_events(session_id, data_root=data_root)
        created = next((event for event in events if event.get("type") == "session_created"), None)
        if created is None:
            continue
        if created.get("participant_id") != participant_id or created.get("run_id") != run_id:
            continue
        if store.fold(events)["status"] != "ended":
            found.append(session_id)
    return sorted(found)


def create_session(
    run_id: str,
    participant_id: str,
    note: str = "",
    *,
    data_root: Path,
    seed: int | None = None,
    now: datetime | None = None,
) -> str:
    if not isinstance(note, str):
        raise ValueError("note 必须是字符串")
    if not participant_ok(participant_id):
        raise ValueError("participant_id 不合法")
    if seed is None:
        seed = secrets.randbelow(2**31)
    elif type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("seed 不合法")
    if not store.run_ready(run_id, data_root):
        raise ValueError("run 未就绪")
    sample = sample_knowledge(run_id, participant_id=participant_id, seed=seed, data_root=data_root)
    when = now if now is not None else datetime.now()
    session_id = ""
    path = None
    for _ in range(5):
        session_id = f"{participant_id}-{when.strftime('%Y%m%d-%H%M%S')}"
        path = session_path(session_id, data_root)
        if path.exists():
            raise FileExistsError(session_id)
        if (store.sessions_dir(data_root) / f"{session_id}.jsonl").is_file():
            when += timedelta(seconds=1)
            continue
        break
    else:
        raise FileExistsError(session_id)
    event = {
        "seq": 1,
        "ts": now_iso(),
        "type": "session_created",
        "session_id": session_id,
        "participant_id": participant_id,
        "run_id": run_id,
        "note": note,
        "phase": "knowledge",
        "seed": seed,
        "rubric": {"fit": RUBRIC["fit"]},
        "environment": store.environment_snapshot(run_id, data_root),
        "open_qa_session_ids": open_qa_session_ids(data_root, participant_id, run_id),
        "excluded_knowledge_ids": sample["excluded_knowledge_ids"],
        "sample": {
            "sampler": sample["sampler"],
            "omniquery_without_time": sample["omniquery_without_time"],
            "pattern": sample["pattern"],
            "quartile_bounds": sample["quartile_bounds"],
            "items": sample["items"],
        },
        "persons": sample["persons"],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with session_lock(session_id):
        _write_line(path, event, exclusive=True)
    return session_id


def _write_line(path: Path, event: dict, *, exclusive: bool) -> None:
    with path.open("x" if exclusive else "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _last_seq(path: Path) -> int:
    last = ""
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                last = line
    return json.loads(last)["seq"] if last else 0


def append_event(session_id: str, type_: str, payload: dict, *, data_root: Path, ts: str | None = None) -> dict:
    path = session_path(session_id, data_root)
    with session_lock(session_id):
        if not path.is_file():
            raise FileNotFoundError(path)
        body = {key: value for key, value in payload.items() if key not in ("seq", "ts", "type")}
        event = {"seq": _last_seq(path) + 1, "ts": ts or now_iso(), "type": type_, **body}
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


def _millis(start: str, end: str) -> int:
    delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    return max(0, int(delta.total_seconds() * 1000))


def dwell_ms(events: list[dict]) -> dict[int, int]:
    rates: dict[int, int] = {}
    open_order = None
    open_ts = None
    closed = False

    def close(ts: str) -> None:
        nonlocal open_order, open_ts
        if open_order is None or open_ts is None:
            return
        rates[open_order] = rates.get(open_order, 0) + _millis(open_ts, ts)
        open_order = None
        open_ts = None

    for event in events:
        kind = event["type"]
        if kind == "item_shown":
            close(event["ts"])
            open_order = event["order"]
            open_ts = event["ts"]
        elif kind in ("ratings_submitted", "session_ended"):
            close(event["ts"])
            closed = True
            break
    if not closed and open_order is not None and events:
        close(events[-1]["ts"])
    return rates


def _blank() -> dict:
    return {
        "session_id": None,
        "participant_id": None,
        "run_id": None,
        "note": None,
        "seed": None,
        "phase": None,
        "created_at": None,
        "status": "created",
        "submitted": False,
        "ended_by": None,
        "named": False,
        "cursor": None,
        "open_qa_session_ids": [],
        "persons": [],
        "items": [],
    }


def _apply_created(state: dict, items: dict, event: dict) -> None:
    state["session_id"] = event["session_id"]
    state["participant_id"] = event["participant_id"]
    state["run_id"] = event["run_id"]
    state["note"] = event.get("note")
    state["seed"] = event.get("seed")
    state["phase"] = event.get("phase")
    state["created_at"] = event["ts"]
    state["open_qa_session_ids"] = list(event.get("open_qa_session_ids") or [])
    for raw in event["sample"]["items"]:
        items[raw["order"]] = {
            "order": raw["order"],
            "knowledge_id": raw["knowledge_id"],
            "source": raw["source"],
            "subtype": raw.get("subtype"),
            "time_quartile": raw.get("time_quartile"),
            "median_time": raw.get("median_time"),
            "original_text": raw["original_text"],
            "display_text": raw["display_text"],
            "score": None,
            "rated_at": None,
            "rate_ms": None,
        }
    state["persons"] = [
        {
            "p": raw["p"],
            "cluster_id": raw["cluster_id"],
            "canonical_label": raw["canonical_label"],
            "number": raw["number"],
            "faces": raw["faces"],
            "name": None,
        }
        for raw in event.get("persons") or []
    ]
    state["named"] = not state["persons"]


def _apply_names(state: dict, items: dict, event: dict) -> None:
    named = {row["p"]: row.get("name") for row in event.get("persons") or []}
    for person in state["persons"]:
        if person["p"] in named:
            person["name"] = named[person["p"]]
    for row in event.get("items") or []:
        item = items.get(row["order"])
        if item is not None:
            item["display_text"] = row["display_text"]
    state["named"] = True


def fold(events: list[dict]) -> dict:
    state = _blank()
    items: dict[int, dict] = {}
    locked = False
    for event in events:
        kind = event["type"]
        if kind == "session_created":
            _apply_created(state, items, event)
            continue
        if locked:
            if kind == "session_ended" and state["status"] != "ended":
                state["status"] = "ended"
                state["ended_by"] = event.get("by")
            continue
        if kind == "session_started" and state["status"] == "created":
            state["status"] = "started"
        elif kind == "persons_named":
            _apply_names(state, items, event)
        elif kind == "item_shown":
            state["cursor"] = event["order"]
        elif kind == "rating_changed":
            item = items.get(event["order"])
            if item is not None:
                item["score"] = event["score"]
                item["rated_at"] = event["ts"]
        elif kind == "ratings_submitted":
            state["submitted"] = True
            locked = True
        elif kind == "session_ended":
            state["status"] = "ended"
            state["ended_by"] = event.get("by")
            locked = True
    for order, rate in dwell_ms(events).items():
        if order in items:
            items[order]["rate_ms"] = rate
    state["items"] = [items[order] for order in sorted(items)]
    return state
