"""Question-level replay data from one participant's study sessions."""

from __future__ import annotations

import copy
import re
from pathlib import Path

from mgx.study import store
from mgx.study.offline_html import build_offline_html, embed_photos

_WEB = Path(__file__).resolve().parents[2] / "web" / "study"
_PHASE_ORDER = ("prompt", "free", "practice", None)
_PHASE_LABEL = {"prompt": "情境提示", "free": "自由提问", "practice": "练习"}
_TO_LABEL = {"left": "A", "right": "B", "tie": "tie"}
_WHEN = re.compile(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})$")


def load_states(participant_id: str, *, data_root: Path) -> list[dict]:
    states = []
    for session_id in store.list_session_ids(data_root):
        state = store.fold(store.read_events(session_id, data_root=data_root))
        if state["participant_id"] == participant_id:
            states.append(state)
    states.sort(key=lambda item: (item["created_at"] or "", item["session_id"] or ""))
    return states


def _when(session_id: str, created_at: str | None) -> str:
    match = _WHEN.search(session_id or "")
    if match:
        year, month, day, hour, minute, _second = match.groups()
        return f"{year}-{month}-{day} {hour}:{minute}"
    return created_at or session_id


def _phase_key(phase: str | None) -> tuple:
    if phase in _PHASE_ORDER:
        return (_PHASE_ORDER.index(phase), "")
    return (len(_PHASE_ORDER), str(phase))


def _label(phase: str | None) -> str:
    if phase is None:
        return "未标阶段"
    return _PHASE_LABEL.get(phase, str(phase))


def _ratings(raw: dict | None) -> dict | None:
    if not raw:
        return None

    def side(slot: str) -> dict:
        scores = raw.get(slot) or {}
        return {"upa": scores.get("upa"), "upc": scores.get("upc")}

    preference = raw.get("preference")
    return {
        "A": side("left"),
        "B": side("right"),
        "preference": None if preference is None else _TO_LABEL.get(preference, preference),
        "comment": raw.get("comment") or "",
    }


def _panel_from_display(side: dict) -> dict:
    failed = bool(side.get("failed"))
    return {
        "answer": "" if failed else (side.get("answer") or ""),
        "failed": failed,
        "knowledge_count": int(side.get("knowledge_count") or 0),
        "photos": [
            {
                "photo_id": photo["photo_id"],
                "time": photo.get("time"),
                "location": photo.get("location"),
                "cited": bool(photo.get("cited")),
            }
            for photo in side.get("photos") or []
        ],
    }


def _via(raw: dict) -> dict:
    item = {}
    for key in ("edge", "from_photo_id", "weight"):
        if key in raw:
            item[key] = raw[key]
    return item


def _enrich(panel: dict, source_name: str, payload: dict) -> None:
    by_id: dict[int, dict] = {}
    for photo in payload.get("photos") or []:
        by_id.setdefault(photo["photo_id"], photo)
    for photo in panel["photos"]:
        src = by_id.get(photo["photo_id"]) or {}
        photo["expanded"] = bool(src.get("expanded"))
        photo["in_pool"] = src["in_pool"] if "in_pool" in src else None
        photo["via"] = [_via(item) for item in src.get("via") or []]
        photo["matched_domains"] = src.get("matched_domains") or {}
    panel["method"] = source_name
    panel["knowledge"] = [
        {
            "title": item.get("title") or "",
            "summary": item.get("summary") or "",
            "knowledge_type": item.get("knowledge_type") or "",
        }
        for item in payload.get("knowledge") or []
    ]


def _turn(turn: dict, *, mode: str) -> dict:
    shown = turn["answer_shown"]
    display = shown.get("display") if shown else None
    panels = None
    if display:
        panels = {
            "A": _panel_from_display(display.get("left") or {}),
            "B": _panel_from_display(display.get("right") or {}),
        }
        if mode == "researcher":
            slots = shown.get("slots") or {}
            payloads = shown.get("methods") or {}
            for label, slot in (("A", "left"), ("B", "right")):
                name = slots.get(slot) or ""
                _enrich(panels[label], name, payloads.get(name) or {})
    body = {
        "turn": turn["turn"],
        "question": turn["question"],
        "status": turn["status"],
        "panels": panels,
        "ratings": _ratings(turn["ratings"]),
        "skip": turn["skip"],
    }
    if mode == "researcher":
        body["plan"] = shown.get("plan") if shown else None
    return body


def build_replay_data(
    participant_id: str,
    *,
    mode: str,
    data_root: Path,
    include_practice: bool = False,
    states: list[dict] | None = None,
) -> dict:
    if mode not in ("participant", "researcher"):
        raise ValueError("mode 必须是 participant 或 researcher")
    if states is None:
        states = load_states(participant_id, data_root=data_root)
    grouped: dict[str | None, list] = {}
    for state in states:
        phase = state["phase"]
        if phase == "practice" and not include_practice:
            continue
        turns = [_turn(turn, mode=mode) for turn in state["turns"]]
        if not turns:
            continue
        grouped.setdefault(phase, []).append(
            {
                "session_id": state["session_id"],
                "when": _when(state["session_id"], state["created_at"]),
                "run_id": state["run_id"],
                "turns": turns,
            }
        )
    groups = []
    for phase in sorted(grouped, key=_phase_key):
        sessions = grouped[phase]
        if sessions:
            groups.append({"phase": phase, "label": _label(phase), "sessions": sessions})
    return {"participant_id": participant_id, "groups": groups}


def practice_session_count(states: list[dict]) -> int:
    return sum(1 for state in states if state["phase"] == "practice")


def _photo_rows(data: dict):
    for group in data["groups"]:
        for session in group["sessions"]:
            run_id = session["run_id"]
            for turn in session["turns"]:
                panels = turn["panels"] or {}
                for slot in ("A", "B"):
                    panel = panels.get(slot) or {}
                    for photo in panel.get("photos") or []:
                        yield run_id, photo


def collect_photo_items(data: dict) -> list[tuple[str, int]]:
    return [(run_id, int(photo["photo_id"])) for run_id, photo in _photo_rows(data)]


def cited_photo_keys(data: dict) -> set[tuple[str, int]]:
    """Photos cited in at least one panel. These are the only ones that get a large JPEG."""
    return {
        (str(run_id), int(photo["photo_id"]))
        for run_id, photo in _photo_rows(data)
        if photo.get("cited")
    }


def _read_web(name: str) -> str:
    return (_WEB / name).read_text(encoding="utf-8")


def render_replay_html(
    participant_id: str,
    *,
    mode: str,
    data_root: Path,
    include_practice: bool = False,
    states: list[dict] | None = None,
) -> str:
    data = build_replay_data(
        participant_id,
        mode=mode,
        data_root=data_root,
        include_practice=include_practice,
        states=states,
    )
    photos = embed_photos(
        collect_photo_items(data),
        data_root=data_root,
        large_keys=cited_photo_keys(data),
    )
    if mode == "participant":
        data = copy.deepcopy(data)
        for group in data["groups"]:
            for session in group["sessions"]:
                session["run_id"] = ""
        photos = {f":{key.rsplit(':', 1)[-1]}": value for key, value in photos.items()}
    title = f"问答回放 · {participant_id}"
    extra = ""
    if mode == "researcher":
        title = f"问答回放（研究者） · {participant_id}"
        extra = _read_web("qa_replay_researcher.js")
    return build_offline_html(
        title=title,
        data=data,
        page_script=_read_web("qa_replay.js"),
        photos=photos,
        extra_script=extra,
        extra_css=_read_web("qa_replay.css"),
    )


def default_export_path(participant_id: str, mode: str, *, data_root: Path) -> Path:
    return data_root / "study_exports" / f"{participant_id}-qa-{mode}.html"


def write_replay(
    participant_id: str,
    *,
    mode: str,
    data_root: Path,
    include_practice: bool = False,
    out: Path | None = None,
) -> Path:
    states = load_states(participant_id, data_root=data_root)
    if not states:
        raise FileNotFoundError(f"没有参与者 {participant_id} 的 session")
    page = render_replay_html(
        participant_id,
        mode=mode,
        data_root=data_root,
        include_practice=include_practice,
        states=states,
    )
    path = out or default_export_path(participant_id, mode, data_root=data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return path


def export_summary(states: list[dict], data: dict, *, include_practice: bool) -> str:
    turns = sum(len(session["turns"]) for group in data["groups"] for session in group["sessions"])
    omitted = 0 if include_practice else practice_session_count(states)
    return f"{turns} 题，练习 session {omitted} 个未写入"
