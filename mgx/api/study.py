"""Study session API: blind participant flow and researcher console."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_file, send_from_directory

from mgx.ask.service import ask
from mgx.photo_io.manifest import load_manifest, run_dir, runs_root
from mgx.study import store
from mgx.study.assign import assign_slots
from mgx.study.export import export_zip, rating_rows, ratings_csv
from mgx.study.rubric import RUBRIC
from mgx.study.view import build_display, parse_rating, parse_ratings, participant_view, photo_meta, to_slot

WEB_DIR = Path(__file__).resolve().parents[2] / "web"
_UI_ACTIONS = frozenset({"expand_photos", "collapse_photos", "open_photo", "close_photo", "click_citation"})
_SKIP_REASONS = frozenset({"typo", "unrelated", "system_error", "other"})

study_bp = Blueprint("study", __name__)


class Conflict(Exception):
    """Current session or turn does not allow this operation."""


def _root() -> Path:
    return Path(current_app.config["MGX_DATA_ROOT"])


def _state(sid: str) -> dict:
    return store.fold(store.read_events(sid, data_root=_root()))


def _ok(sid: str):
    return jsonify(participant_view(_state(sid)))


def _body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("请求体必须是 JSON 对象")
    return body


def _recover(sid: str) -> None:
    with store.session_lock(sid):
        current = store.current_turn(_state(sid))
        if current is None or current["status"] != "asking":
            return
        if current["asked_at"] < store.PROCESS_STARTED_AT:
            store.append_event(
                sid, "ask_failed",
                {"turn": current["turn"], "error": "server restarted"},
                data_root=_root(),
            )


def _require_answered(state: dict, turn: object) -> dict:
    current = store.current_turn(state)
    if type(turn) is not int or current is None or current["turn"] != turn or current["status"] != "answered":
        raise Conflict("当前题目不能进行此操作")
    return current


def _end(sid: str, by: str):
    with store.session_lock(sid):
        if _state(sid)["status"] == "ended":
            raise Conflict("实验已结束")
        store.append_event(sid, "session_ended", {"by": by}, data_root=_root())
    return _ok(sid)


def _shown_event(result: dict, *, turn: int, answer_index: int, slots: dict, run_id: str, ask_ms: int) -> dict:
    panels = result["panels"]
    photo_ids: list[int] = []
    seen: set[int] = set()
    for panel in panels:
        for photo in panel["photos"]:
            pid = photo["photo_id"]
            if pid not in seen:
                seen.add(pid)
                photo_ids.append(pid)
    meta = photo_meta(run_dir(run_id, data_root=_root()) / "run.db", photo_ids)
    return {
        "turn": turn,
        "answer_index": answer_index,
        "query_id": result["query_id"],
        "slots": slots,
        "plan": result["plan"],
        "plan_ms": result["plan_ms"],
        "plan_call": result["plan_call"],
        "methods": {
            panel["method"]: {key: value for key, value in panel.items() if key not in ("slot", "method")}
            for panel in panels
        },
        "display": {panel["slot"]: build_display(panel, meta, run_id) for panel in panels},
        "ask_ms": ask_ms,
    }


def _session_row(state: dict) -> dict:
    view = participant_view(state)
    return {
        "session_id": state["session_id"],
        "participant_id": state["participant_id"],
        "run_id": state["run_id"],
        "status": state["status"],
        "completed": view["completed"],
        "skipped": view["skipped"],
        "created_at": state["created_at"],
        "note": state["note"],
        "phase": state["phase"],
    }


@study_bp.errorhandler(ValueError)
def _bad_request(exc: ValueError):
    return jsonify({"error": str(exc)}), 400


@study_bp.errorhandler(FileNotFoundError)
def _missing_session(exc: FileNotFoundError):
    return jsonify({"error": "session not found"}), 404


@study_bp.errorhandler(FileExistsError)
def _duplicate_session(exc: FileExistsError):
    return jsonify({"error": str(exc)}), 409


@study_bp.errorhandler(Conflict)
def _conflict(exc: Conflict):
    return jsonify({"error": str(exc)}), 409


@study_bp.get("/api/study/rubric")
def rubric():
    return jsonify(RUBRIC)


@study_bp.get("/api/study/runs")
def study_runs():
    root = _root()
    base = runs_root(root)
    runs = []
    if base.is_dir():
        children = sorted(
            (p for p in base.iterdir() if (p / "run_manifest.json").is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for child in children:
            manifest = load_manifest(child.name, data_root=root)
            run_id = manifest.get("run_id", child.name)
            runs.append({
                "run_id": run_id,
                "photo_count": manifest.get("photo_count", 0),
                "ready": store.run_ready(run_id, root),
            })
    return jsonify({"runs": runs})


@study_bp.get("/api/study/sessions")
def study_sessions():
    root = _root()
    rows = [_session_row(store.fold(store.read_events(sid, data_root=root))) for sid in store.list_session_ids(root)]
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return jsonify({"sessions": rows})


@study_bp.post("/api/study/sessions")
def create():
    body = _body()
    run_id = body.get("run_id")
    participant_id = body.get("participant_id")
    note = body.get("note", "")
    phase = body.get("phase")
    if not isinstance(run_id, str) or not isinstance(participant_id, str):
        raise ValueError("run_id 与 participant_id 必填")
    if not isinstance(note, str):
        raise ValueError("note 必须是字符串")
    if phase not in store.PHASES:
        raise ValueError("phase 必须是 practice、prompt 或 free")
    sid = store.create_session(run_id, participant_id, note, phase=phase, data_root=_root())
    return jsonify({"session_id": sid}), 201


@study_bp.get("/api/study/sessions/<sid>/view")
def session_view(sid: str):
    _recover(sid)
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/start")
def start(sid: str):
    with store.session_lock(sid):
        status = _state(sid)["status"]
        if status == "ended":
            raise Conflict("实验已结束")
        if status == "created":
            store.append_event(sid, "session_started", {}, data_root=_root())
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/questions")
def questions(sid: str):
    _recover(sid)
    question = _body().get("question")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("问题不能为空")
    question = question.strip()
    with store.session_lock(sid):
        state = _state(sid)
        status = state["status"]
        if status != "started":
            raise Conflict("实验尚未开始" if status == "created" else "实验已结束")
        if store.current_turn(state) is not None:
            raise Conflict("有未完成的题目")
        turn = len(state["turns"]) + 1
        answer_index = state["answer_count"]
        seed = state["seed"]
        run_id = state["run_id"]
        store.append_event(sid, "question_submitted", {"turn": turn, "question": question}, data_root=_root())
    slots = assign_slots(seed, answer_index)
    started = time.perf_counter()
    try:
        result = ask(run_id, question, data_root=_root(), slots=slots)
    except Exception as exc:  # ask() 的 ValueError 也记失败，不能落到 400 处理器
        store.append_event(
            sid, "ask_failed",
            {"turn": turn, "error": f"{type(exc).__name__}: {exc}"},
            data_root=_root(),
        )
        return jsonify({"error": "提问失败，请重新提问", "view": participant_view(_state(sid))}), 502
    store.append_event(
        sid, "answer_shown",
        _shown_event(result, turn=turn, answer_index=answer_index, slots=slots, run_id=run_id,
                     ask_ms=int((time.perf_counter() - started) * 1000)),
        data_root=_root(),
    )
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/ui")
def ui(sid: str):
    body = _body()
    with store.session_lock(sid):
        _require_answered(_state(sid), body.get("turn"))
        action = body.get("action")
        if action not in _UI_ACTIONS:
            raise ValueError(f"action 不合法：{action!r}")
        slot = body.get("slot")
        ref = body.get("ref")
        if ref is not None and not isinstance(ref, str):
            raise ValueError("ref 必须是字符串或 null")
        store.append_event(
            sid, "ui",
            {"turn": body["turn"], "action": action, "slot": None if slot is None else to_slot(slot), "ref": ref},
            data_root=_root(),
        )
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/rating")
def rating(sid: str):
    body = _body()
    with store.session_lock(sid):
        _require_answered(_state(sid), body.get("turn"))
        field, slot, value = parse_rating(body.get("field"), body.get("slot"), body.get("value"))
        store.append_event(
            sid, "rating_changed",
            {"turn": body["turn"], "field": field, "slot": slot, "value": value},
            data_root=_root(),
        )
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/submit")
def submit(sid: str):
    body = _body()
    with store.session_lock(sid):
        current = _require_answered(_state(sid), body.get("turn"))
        ratings = parse_ratings(body.get("ratings"))
        shown_at = datetime.fromisoformat(current["answer_shown"]["ts"])
        rate_ms = int((datetime.now(timezone.utc) - shown_at).total_seconds() * 1000)
        store.append_event(
            sid, "turn_submitted",
            {"turn": body["turn"], "ratings": ratings, "rate_ms": rate_ms},
            data_root=_root(),
        )
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/skip")
def skip(sid: str):
    body = _body()
    reason = body.get("reason")
    note = body.get("note", "")
    with store.session_lock(sid):
        _require_answered(_state(sid), body.get("turn"))
        if reason not in _SKIP_REASONS:
            raise ValueError(f"reason 不合法：{reason!r}")
        if not isinstance(note, str):
            raise ValueError("note 必须是字符串")
        store.append_event(
            sid, "turn_skipped",
            {"turn": body["turn"], "reason": reason, "note": note},
            data_root=_root(),
        )
    return _ok(sid)


@study_bp.post("/api/study/sessions/<sid>/finish")
def finish(sid: str):
    return _end(sid, "participant")


@study_bp.post("/api/study/sessions/<sid>/end")
def end(sid: str):
    return _end(sid, "admin")


@study_bp.get("/api/study/sessions/<sid>/events")
def events(sid: str):
    return jsonify({"events": store.read_events(sid, data_root=_root())})


@study_bp.get("/api/study/sessions/<sid>/log.jsonl")
def log_jsonl(sid: str):
    path = store.session_path(sid, _root())
    if not path.is_file():
        raise FileNotFoundError(sid)
    return send_file(path, mimetype="application/x-ndjson", as_attachment=True, download_name=f"{sid}.jsonl")


@study_bp.get("/api/study/sessions/<sid>/ratings.csv")
def ratings_download(sid: str):
    payload = ratings_csv(rating_rows(store.read_events(sid, data_root=_root())))
    return send_file(BytesIO(payload), mimetype="text/csv", as_attachment=True, download_name=f"{sid}-ratings.csv")


@study_bp.get("/api/study/export.zip")
def export_download():
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return send_file(
        BytesIO(export_zip(_root())),
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"study-export-{stamp}.zip",
    )


def _page(name: str):
    return send_from_directory(WEB_DIR / "study", name)


@study_bp.get("/study/admin")
def admin_page():
    return _page("admin.html")


@study_bp.get("/study/s/<sid>")
def participant_page(sid: str):
    return _page("participant.html")


@study_bp.get("/study/replay")
@study_bp.get("/study/replay/<sid>")
def replay_page(sid: str | None = None):
    return _page("replay.html")
