"""Knowledge-rating CSV. One row per scored sentence."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from mgx.study import knowledge_store

COLUMNS = [
    "participant_id",
    "session_id",
    "run_id",
    "order",
    "knowledge_id",
    "source",
    "subtype",
    "time_quartile",
    "display_text",
    "original_text",
    "score",
    "rate_ms",
    "rated_at",
]


def rating_rows(events: list[dict]) -> list[dict]:
    state = knowledge_store.fold(events)
    rows = []
    for item in state["items"]:
        if item["score"] is None:
            continue
        rows.append({
            "participant_id": state["participant_id"],
            "session_id": state["session_id"],
            "run_id": state["run_id"],
            "order": item["order"],
            "knowledge_id": item["knowledge_id"],
            "source": item["source"],
            "subtype": item["subtype"] or "",
            "time_quartile": "" if item["time_quartile"] is None else item["time_quartile"],
            "display_text": item["display_text"],
            "original_text": item["original_text"],
            "score": item["score"],
            "rate_ms": "" if item["rate_ms"] is None else item["rate_ms"],
            "rated_at": item["rated_at"] or "",
        })
    rows.sort(key=lambda row: row["order"])
    return rows


def _cell(value) -> str:
    if value is None:
        return ""
    return str(value)


def ratings_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({column: _cell(row.get(column)) for column in COLUMNS})
    return buf.getvalue().encode("utf-8")


def all_rows(data_root: Path) -> list[dict]:
    rows: list[dict] = []
    for session_id in knowledge_store.list_session_ids(data_root):
        rows.extend(rating_rows(knowledge_store.read_events(session_id, data_root=data_root)))
    rows.sort(key=lambda row: (row["session_id"], row["order"]))
    return rows
