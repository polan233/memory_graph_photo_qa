"""Study session API: blind participant flow and researcher console."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, request, send_file, send_from_directory

from mgx.ask.service import ask
from mgx.config import PUBLIC_PREFIX
from mgx.photo_io.manifest import load_manifest, run_dir, runs_root
from mgx.study import knowledge_store, run_labels, store
from mgx.study.assign import assign_slots
from mgx.study.export import export_zip, rating_rows, ratings_csv
from mgx.study.participant_export import build_participant_export
from mgx.study.knowledge_export import rating_rows as knowledge_rating_rows
from mgx.study.knowledge_export import ratings_csv as knowledge_ratings_csv
from mgx.study.knowledge_replay import load_states as load_knowledge_states
from mgx.study.knowledge_replay import render_replay_html as render_knowledge_html
from mgx.study.knowledge_text import render_text
from mgx.study.knowledge_view import participant_view as knowledge_participant_view
from mgx.study.knowledge_view import step_of
from mgx.study.qa_replay import build_replay_data, load_states as load_qa_states
from mgx.study.qa_replay import render_replay_html as render_qa_html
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
    if by == "participant":
        participant_id = _state(sid)["participant_id"]
        build_participant_export(participant_id, data_root=_root())
        view = participant_view(_state(sid))
        view["export"] = {"download_url": f"/api/study/participants/{participant_id}/export.zip"}
        return jsonify(view)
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
    labels = run_labels.load_labels(root)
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
                "label": labels.get(run_id, ""),
                "photo_count": manifest.get("photo_count", 0),
                "ready": store.run_ready(run_id, root),
            })
    return jsonify({"runs": runs})


@study_bp.put("/api/study/runs/<run_id>/label")
def set_run_label(run_id: str):
    body = _body()
    label = body.get("label")
    if not isinstance(label, str) or len(label) > 64:
        raise ValueError("label 必须是 ≤64 字符的字符串")
    if not (runs_root(_root()) / run_id / "run_manifest.json").is_file():
        raise FileNotFoundError(run_id)
    labels = run_labels.set_label(run_id, label, _root())
    return jsonify({"run_id": run_id, "label": labels.get(run_id, "")})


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


@study_bp.get("/api/study/participants/<participant_id>/export.zip")
def participant_export_download(participant_id: str):
    path = _root() / "study_exports" / "participants" / participant_id / "participant_export.zip"
    if not path.is_file():
        raise FileNotFoundError(participant_id)
    return send_file(path, mimetype="application/zip", as_attachment=True, download_name=f"{participant_id}-export.zip")


@study_bp.get("/api/study/export.zip")
def export_download():
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return send_file(
        BytesIO(export_zip(_root())),
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"study-export-{stamp}.zip",
    )


def _kstate(sid: str) -> dict:
    return knowledge_store.fold(knowledge_store.read_events(sid, data_root=_root()))


def _kok(sid: str):
    return jsonify(knowledge_participant_view(_kstate(sid)))


def _require_rating(state: dict) -> None:
    if state["status"] == "ended" or state["submitted"]:
        raise Conflict("打分已结束")
    if state["status"] != "started":
        raise Conflict("请先开始")
    if not state["named"]:
        raise Conflict("请先填写称呼")


def _parse_names(raw, persons: list[dict]) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError("names 必须是数组")
    allowed = {person["p"] for person in persons}
    seen: set[int] = set()
    cleaned = []
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("称呼格式不正确")
        number = row.get("p")
        if type(number) is not int or number not in allowed or number in seen:
            raise ValueError("称呼格式不正确")
        seen.add(number)
        name = row.get("name")
        if name is None:
            cleaned.append({"p": number, "name": None})
            continue
        if not isinstance(name, str) or any(char in name for char in "\n\r"):
            raise ValueError("称呼格式不正确")
        name = name.strip()
        if len(name) > 16:
            raise ValueError("称呼过长")
        cleaned.append({"p": number, "name": name or None})
    for number in sorted(allowed - seen):
        cleaned.append({"p": number, "name": None})
    cleaned.sort(key=lambda row: row["p"])
    return cleaned


def _names_event(state: dict, cleaned: list[dict]) -> dict:
    by_p = {person["p"]: person for person in state["persons"]}
    names = {}
    logged = []
    for row in cleaned:
        person = by_p[row["p"]]
        if row["name"]:
            names[person["number"]] = row["name"]
        logged.append({
            "p": person["p"],
            "cluster_id": person["cluster_id"],
            "number": person["number"],
            "canonical_label": person["canonical_label"],
            "name": row["name"],
        })
    items = [
        {"order": item["order"], "display_text": render_text(item["original_text"], names)}
        for item in state["items"]
    ]
    return {"persons": logged, "items": items}


def _score_snapshot(events: list[dict], ts: str) -> list[dict]:
    preview = knowledge_store.fold([*events, {"type": "ratings_submitted", "ts": ts, "scores": []}])
    return [
        {
            "order": item["order"],
            "score": item["score"],
            "rate_ms": item["rate_ms"],
            "rated_at": item["rated_at"],
        }
        for item in preview["items"]
    ]


@study_bp.get("/api/study/knowledge/open-qa")
def knowledge_open_qa():
    participant_id = request.args.get("participant_id", "")
    run_id = request.args.get("run_id", "")
    if not run_id or not knowledge_store.participant_ok(participant_id):
        raise ValueError("run_id 与 participant_id 必填")
    return jsonify({
        "open_qa_session_ids": knowledge_store.open_qa_session_ids(_root(), participant_id, run_id),
    })


@study_bp.post("/api/study/knowledge/sessions")
def knowledge_create():
    body = _body()
    run_id = body.get("run_id")
    participant_id = body.get("participant_id")
    note = body.get("note", "")
    if not isinstance(run_id, str) or not isinstance(participant_id, str):
        raise ValueError("run_id 与 participant_id 必填")
    if not isinstance(note, str):
        raise ValueError("note 必须是字符串")
    if "seed" in body and type(body.get("seed")) is not int:
        raise ValueError("seed 不合法")
    sid = knowledge_store.create_session(
        run_id, participant_id, note, data_root=_root(), seed=body.get("seed"),
    )
    created = knowledge_store.read_events(sid, data_root=_root())[0]
    return jsonify({"session_id": sid, "open_qa_session_ids": created["open_qa_session_ids"]}), 201


@study_bp.get("/api/study/knowledge/sessions")
def knowledge_sessions():
    root = _root()
    rows = []
    for sid in knowledge_store.list_session_ids(root):
        state = knowledge_store.fold(knowledge_store.read_events(sid, data_root=root))
        rows.append({
            "session_id": state["session_id"],
            "participant_id": state["participant_id"],
            "run_id": state["run_id"],
            "status": state["status"],
            "step": step_of(state),
            "total": len(state["items"]),
            "rated": sum(item["score"] is not None for item in state["items"]),
            "submitted": state["submitted"],
            "note": state["note"],
            "created_at": state["created_at"],
        })
    rows.sort(key=lambda row: row["created_at"] or "", reverse=True)
    return jsonify({"sessions": rows})


@study_bp.get("/api/study/knowledge/sessions/<sid>/view")
def knowledge_view(sid: str):
    return _kok(sid)


@study_bp.post("/api/study/knowledge/sessions/<sid>/start")
def knowledge_start(sid: str):
    with knowledge_store.session_lock(sid):
        state = _kstate(sid)
        if state["status"] == "ended":
            raise Conflict("打分已结束")
        if state["status"] == "created":
            knowledge_store.append_event(sid, "session_started", {}, data_root=_root())
    return _kok(sid)


@study_bp.post("/api/study/knowledge/sessions/<sid>/names")
def knowledge_names(sid: str):
    body = _body()
    with knowledge_store.session_lock(sid):
        state = _kstate(sid)
        if state["status"] == "ended" or state["submitted"]:
            raise Conflict("打分已结束")
        if state["status"] != "started":
            raise Conflict("请先开始")
        if not state["persons"]:
            raise Conflict("没有需要填写的称呼")
        if state["named"]:
            raise Conflict("已经记过称呼")
        payload = _names_event(state, _parse_names(body.get("names"), state["persons"]))
        knowledge_store.append_event(sid, "persons_named", payload, data_root=_root())
    return _kok(sid)


@study_bp.post("/api/study/knowledge/sessions/<sid>/shown")
def knowledge_shown(sid: str):
    body = _body()
    with knowledge_store.session_lock(sid):
        state = _kstate(sid)
        _require_rating(state)
        order = body.get("order")
        if type(order) is not int or order not in {item["order"] for item in state["items"]}:
            raise ValueError("条目不存在")
        knowledge_store.append_event(sid, "item_shown", {"order": order}, data_root=_root())
    return _kok(sid)


@study_bp.post("/api/study/knowledge/sessions/<sid>/rating")
def knowledge_rating(sid: str):
    body = _body()
    with knowledge_store.session_lock(sid):
        state = _kstate(sid)
        _require_rating(state)
        order = body.get("order")
        score = body.get("score")
        if type(order) is not int or order not in {item["order"] for item in state["items"]}:
            raise ValueError("条目不存在")
        if type(score) is not int or not 1 <= score <= 5:
            raise ValueError("分数不合法")
        knowledge_store.append_event(
            sid, "rating_changed", {"order": order, "score": score}, data_root=_root(),
        )
    return _kok(sid)


@study_bp.post("/api/study/knowledge/sessions/<sid>/submit")
def knowledge_submit(sid: str):
    with knowledge_store.session_lock(sid):
        state = _kstate(sid)
        _require_rating(state)
        if any(item["score"] is None for item in state["items"]):
            raise ValueError("还有句子没打分")
        ts = knowledge_store.now_iso()
        events = knowledge_store.read_events(sid, data_root=_root())
        knowledge_store.append_event(
            sid, "ratings_submitted", {"scores": _score_snapshot(events, ts)}, data_root=_root(), ts=ts,
        )
        knowledge_store.append_event(sid, "session_ended", {"by": "participant"}, data_root=_root())
    return _kok(sid)


@study_bp.post("/api/study/knowledge/sessions/<sid>/end")
def knowledge_end(sid: str):
    with knowledge_store.session_lock(sid):
        if _kstate(sid)["status"] == "ended":
            raise Conflict("打分已结束")
        knowledge_store.append_event(sid, "session_ended", {"by": "admin"}, data_root=_root())
    return _kok(sid)


@study_bp.get("/api/study/knowledge/sessions/<sid>/events")
def knowledge_events(sid: str):
    return jsonify({"events": knowledge_store.read_events(sid, data_root=_root())})


@study_bp.get("/api/study/knowledge/sessions/<sid>/log.jsonl")
def knowledge_log(sid: str):
    path = knowledge_store.session_path(sid, _root())
    if not path.is_file():
        raise FileNotFoundError(sid)
    return send_file(path, mimetype="application/x-ndjson", as_attachment=True, download_name=f"{sid}.jsonl")


@study_bp.get("/api/study/knowledge/sessions/<sid>/ratings.csv")
def knowledge_csv(sid: str):
    payload = knowledge_ratings_csv(knowledge_rating_rows(knowledge_store.read_events(sid, data_root=_root())))
    return send_file(
        BytesIO(payload), mimetype="text/csv", as_attachment=True, download_name=f"{sid}-knowledge-ratings.csv",
    )


def _replay_mode() -> str:
    mode = request.args.get("mode", "")
    if mode not in ("participant", "researcher"):
        raise ValueError("mode 必须是 participant 或 researcher")
    return mode


def _include_practice() -> bool:
    raw = request.args.get("include_practice", "0")
    if raw not in ("0", "1"):
        raise ValueError("include_practice 必须是 0 或 1")
    return raw == "1"


def _html_attachment(page: str, filename: str):
    return send_file(
        BytesIO(page.encode("utf-8")),
        mimetype="text/html",
        as_attachment=True,
        download_name=filename,
    )


def _no_replay(has_other: bool):
    message = "没有可导出的场次" if has_other else "参与者不存在"
    return jsonify({"error": message}), 404


@study_bp.get("/api/study/participants/<participant_id>/replay/qa")
def participant_qa_replay(participant_id: str):
    mode = _replay_mode()
    include_practice = _include_practice()
    root = _root()
    states = load_qa_states(participant_id, data_root=root)
    if not states:
        return _no_replay(bool(load_knowledge_states(participant_id, data_root=root)))
    data = build_replay_data(
        participant_id,
        mode=mode,
        data_root=root,
        include_practice=include_practice,
        states=states,
    )
    if not data["groups"]:
        return jsonify({"error": "没有可导出的场次"}), 404
    page = render_qa_html(
        participant_id,
        mode=mode,
        data_root=root,
        include_practice=include_practice,
        states=states,
    )
    return _html_attachment(page, f"{participant_id}-qa-{mode}.html")


@study_bp.get("/api/study/participants/<participant_id>/replay/knowledge")
def participant_knowledge_replay(participant_id: str):
    mode = _replay_mode()
    root = _root()
    states = load_knowledge_states(participant_id, data_root=root)
    if not states:
        return _no_replay(bool(load_qa_states(participant_id, data_root=root)))
    page = render_knowledge_html(states, mode=mode, data_root=root)
    return _html_attachment(page, f"{participant_id}-knowledge-{mode}.html")


def _page(name: str):
    text = (WEB_DIR / "study" / name).read_text(encoding="utf-8")
    if PUBLIC_PREFIX:
        text = text.replace('href="/web/', f'href="{PUBLIC_PREFIX}/web/')
        text = text.replace('src="/web/', f'src="{PUBLIC_PREFIX}/web/')
    return Response(text, mimetype="text/html; charset=utf-8")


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


@study_bp.get("/study/k/<sid>")
def knowledge_page(sid: str):
    return _page("knowledge.html")
