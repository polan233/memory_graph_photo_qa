"""Blind per-panel display, participant-facing view and A/B <-> left/right conversion."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mgx.ask.answer import parse_citations
from mgx.config import public_path
from mgx.photo_io.db import connect_run_db
from mgx.study.store import current_turn

LABELS = {"A": "left", "B": "right"}
_TO_LABEL = {"left": "A", "right": "B", "tie": "tie"}
_TO_STORED = {"A": "left", "B": "right", "tie": "tie"}
_SCORE_FIELDS = ("upa", "upc")
_COMMENT_MAX = 2000


def to_slot(label: str) -> str:
    if label not in LABELS:
        raise ValueError(f"label 不合法：{label!r}")
    return LABELS[label]


def photo_meta(run_db_path: Path, photo_ids: list[int]) -> dict[int, dict | None]:
    meta: dict[int, dict | None] = dict.fromkeys(photo_ids)
    if not meta or not run_db_path.is_file():
        return meta
    conn = connect_run_db(run_db_path)
    marks = ",".join("?" * len(meta))
    for row in conn.execute(f"SELECT id, exif_time, address_full FROM photos WHERE id IN ({marks})", list(meta)):
        meta[row["id"]] = {"time": row["exif_time"], "location": row["address_full"]}
    conn.close()
    return meta


def _order_by_first_citation(photos: list[dict], answer: str) -> list[dict]:
    mentioned, _ = parse_citations(answer, photos, [])
    rank = {photo_id: index for index, photo_id in enumerate(mentioned)}
    return sorted(photos, key=lambda photo: (photo["photo_id"] not in rank, rank.get(photo["photo_id"], 0)))


def build_display(panel: dict, meta: dict[int, dict | None], run_id: str) -> dict:
    failed = panel["error"] is not None
    cited = set(panel["cited_photo_ids"])
    photos = []
    for photo in panel["photos"]:
        photo_id = photo["photo_id"]
        row = meta.get(photo_id) or {}
        photos.append(
            {
                "photo_id": photo_id,
                "url": public_path(f"/media/{run_id}/photo/{photo_id}"),
                "thumb_url": public_path(f"/media/{run_id}/thumb/{photo_id}"),
                "time": row.get("time"),
                "location": row.get("location"),
                "cited": photo_id in cited,
            }
        )
    if not failed:
        photos = _order_by_first_citation(photos, panel["answer"])
    return {
        "answer": "" if failed else panel["answer"],
        "photos": photos,
        "knowledge_count": len(panel["knowledge"]),
        "failed": failed,
    }


def _draft(draft: dict) -> dict:
    def side(slot: str) -> dict:
        return {field: draft[slot][field] for field in _SCORE_FIELDS}

    preference = draft["preference"]
    return {
        "A": side("left"),
        "B": side("right"),
        "preference": None if preference is None else _TO_LABEL[preference],
        "comment": draft["comment"],
    }


def _current(turn: dict | None) -> dict | None:
    if turn is None:
        return None
    shown = turn["answer_shown"]
    display = shown.get("display") if shown else None
    return {
        "turn": turn["turn"],
        "question": turn["question"],
        "status": turn["status"],
        "panels": None if display is None else {"A": display["left"], "B": display["right"]},
        "draft": _draft(turn["draft"]),
    }


def participant_view(state: dict) -> dict:
    return {
        "session_id": state["session_id"],
        "status": state["status"],
        "completed": sum(1 for turn in state["turns"] if turn["status"] == "submitted"),
        "skipped": sum(1 for turn in state["turns"] if turn["status"] == "skipped"),
        "current": _current(current_turn(state)),
    }


def parse_rating(field: str, label: str | None, value: Any) -> tuple[str, str | None, Any]:
    if field in _SCORE_FIELDS:
        slot = to_slot(label)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
            raise ValueError(f"{field} 必须是 1–5 的整数")
        return field, slot, value
    if field == "preference":
        if not isinstance(value, str) or value not in _TO_STORED:
            raise ValueError("preference 必须是 A、B 或 tie")
        return field, None, _TO_STORED[value]
    if field == "comment":
        if not isinstance(value, str):
            raise ValueError("comment 必须是字符串")
        text = value.strip()
        if len(text) > _COMMENT_MAX:
            raise ValueError(f"comment 不能超过 {_COMMENT_MAX} 字")
        return field, None, text
    raise ValueError(f"field 不合法：{field!r}")


def parse_ratings(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("ratings 必须是对象")
    parsed = {"left": {}, "right": {}}
    for label in LABELS:
        scores = raw.get(label)
        if not isinstance(scores, dict):
            raise ValueError(f"ratings.{label} 缺失")
        for field in _SCORE_FIELDS:
            _, slot, value = parse_rating(field, label, scores.get(field))
            parsed[slot][field] = value
    _, _, preference = parse_rating("preference", None, raw.get("preference"))
    raw_comment = raw.get("comment", "")
    _, _, comment = parse_rating("comment", None, "" if raw_comment is None else raw_comment)
    return {**parsed, "preference": preference, "comment": comment}
