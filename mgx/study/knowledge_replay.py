"""Offline HTML replay of one participant's knowledge-rating sessions."""

from __future__ import annotations

import re
from pathlib import Path

from mgx.media.face_crop import face_jpeg_bytes
from mgx.study import knowledge_store
from mgx.study.offline_html import build_offline_html, encode_jpeg_bytes

_FACE_EDGE = 200
_FACE_QUALITY = 60

_WEB = Path(__file__).resolve().parents[2] / "web" / "study"
_WHEN = re.compile(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})$")
_KIND = {"stable": "频率", "contextual": "条件", "evolving": "演变"}
_SOURCE_LABEL = {"pattern": "记忆图谱", "omniquery": "滑窗"}


def load_states(participant_id: str, *, data_root: Path) -> list[dict]:
    states = []
    for session_id in knowledge_store.list_session_ids(data_root):
        state = knowledge_store.fold(knowledge_store.read_events(session_id, data_root=data_root))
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


def _kind_label(item: dict) -> str:
    if item["source"] == "omniquery":
        return "OmniQuery"
    subtype = item.get("subtype")
    if subtype in _KIND:
        return _KIND[subtype]
    return subtype or ""


def _means(states: list[dict]) -> list[dict]:
    grouped = {key: [] for key in _SOURCE_LABEL}
    for state in states:
        for item in state["items"]:
            if item["score"] is None or item["source"] not in grouped:
                continue
            grouped[item["source"]].append(item["score"])
    rows = []
    for source, label in _SOURCE_LABEL.items():
        scores = grouped[source]
        if not scores:
            continue
        rows.append({
            "source": source,
            "label": label,
            "mean": round(sum(scores) / len(scores), 2),
            "count": len(scores),
        })
    return rows


def _public_item(item: dict) -> dict:
    return {
        "order": item["order"],
        "text": item["display_text"],
        "score": item["score"],
        "rate_ms": item["rate_ms"],
    }


def _researcher_item(item: dict) -> dict:
    row = _public_item(item)
    row.update({
        "source": item["source"],
        "subtype": item["subtype"],
        "layer": item["time_quartile"],
        "kind_label": _kind_label(item),
        "knowledge_id": item["knowledge_id"],
        "original_text": item["original_text"],
    })
    return row


def embed_faces(states: list[dict], *, data_root: Path) -> dict[str, dict[str, str]]:
    photos: dict[str, dict[str, str]] = {}
    for state in states:
        run_id = state["run_id"]
        for person in state["persons"]:
            for face in person["faces"]:
                key = f"{run_id}:{face['unit_id']}"
                if key in photos:
                    continue
                blob = face_jpeg_bytes(run_id, int(face["unit_id"]), data_root)
                if blob is None:
                    continue
                uri = encode_jpeg_bytes(blob, _FACE_EDGE, _FACE_QUALITY)
                photos[key] = {"thumb": uri, "large": uri}
    return photos


def _persons(state: dict, photos: dict, *, mode: str) -> list[dict]:
    rows = []
    run_id = state["run_id"]
    for person in state["persons"]:
        faces = [
            f"{run_id}:{face['unit_id']}"
            for face in person["faces"]
            if f"{run_id}:{face['unit_id']}" in photos
        ]
        row = {"name": person["name"], "faces": faces}
        if mode == "researcher":
            row["number"] = person["number"]
            row["canonical_label"] = person["canonical_label"]
        rows.append(row)
    return rows


def build_replay_data(states: list[dict], *, mode: str, photos: dict | None = None) -> dict:
    if mode not in ("participant", "researcher"):
        raise ValueError("mode 必须是 participant 或 researcher")
    embedded = photos if photos is not None else {}
    if not states:
        raise ValueError("没有可导出的知识场")
    sessions = []
    for state in states:
        item_fn = _researcher_item if mode == "researcher" else _public_item
        sessions.append({
            "session_id": state["session_id"],
            "when": _when(state["session_id"], state["created_at"]),
            "persons": _persons(state, embedded, mode=mode),
            "items": [item_fn(item) for item in state["items"]],
        })
    data = {"participant_id": states[0]["participant_id"], "sessions": sessions}
    if mode == "researcher":
        data["means"] = _means(states)
    return data


def _read_web(name: str) -> str:
    return (_WEB / name).read_text(encoding="utf-8")


def render_replay_html(states: list[dict], *, mode: str, data_root: Path) -> str:
    photos = embed_faces(states, data_root=data_root)
    data = build_replay_data(states, mode=mode, photos=photos)
    participant_id = data["participant_id"]
    title = f"句子回放 · {participant_id}"
    extra = ""
    if mode == "researcher":
        title = f"句子回放（研究者） · {participant_id}"
        extra = _read_web("knowledge_replay_researcher.js")
    css = _read_web("qa_replay.css") + "\n" + _read_web("knowledge_replay.css")
    return build_offline_html(
        title=title,
        data=data,
        page_script=_read_web("knowledge_replay.js"),
        photos=photos,
        extra_script=extra,
        extra_css=css,
    )


def default_export_path(participant_id: str, mode: str, *, data_root: Path) -> Path:
    return data_root / "study_exports" / f"{participant_id}-knowledge-{mode}.html"


def write_replay(
    participant_id: str,
    *,
    mode: str,
    data_root: Path,
    out: Path | None = None,
) -> Path:
    states = load_states(participant_id, data_root=data_root)
    if not states:
        raise FileNotFoundError(f"没有参与者 {participant_id} 的知识打分")
    page = render_replay_html(states, mode=mode, data_root=data_root)
    path = out or default_export_path(participant_id, mode, data_root=data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    return path


def export_summary(data: dict) -> str:
    sessions = len(data["sessions"])
    items = sum(len(session["items"]) for session in data["sessions"])
    return f"{sessions} 场，{items} 条"
