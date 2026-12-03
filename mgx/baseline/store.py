"""baseline.db schema and row writers (OmniQuery report; never touches graph.db)."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mgx.graph.common import embed_texts, skip_embedding

BASELINE_DDL = """
CREATE TABLE IF NOT EXISTS photo_info (
    photo_id INTEGER PRIMARY KEY,
    memory_id TEXT NOT NULL,
    jpeg_path TEXT,
    exif_time TEXT,
    address_full TEXT,
    address_nearest_poi TEXT,
    address_admin_json TEXT,
    objects TEXT,
    environment TEXT,
    activity TEXT,
    caption TEXT,
    text_blocks TEXT,
    all_text TEXT,
    fuzzy_time TEXT,
    fuzzy_location TEXT,
    people TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS composite_contexts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stage TEXT NOT NULL,
    window_index INTEGER,
    event_name TEXT,
    event_description TEXT,
    memory_ids_json TEXT,
    start_date TEXT,
    end_date TEXT,
    location TEXT,
    fuzzy_time TEXT,
    fuzzy_location TEXT,
    is_multi_days INTEGER,
    importance INTEGER
);
CREATE TABLE IF NOT EXISTS akb_knowledge (
    id TEXT PRIMARY KEY,
    knowledge_type TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    knowledge_json TEXT NOT NULL,
    confidence REAL,
    source_run_id TEXT,
    title_embedding_json TEXT,
    summary_embedding_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS photo_field_embeddings (
    photo_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    PRIMARY KEY (photo_id, field, text_hash, model)
);
CREATE INDEX IF NOT EXISTS idx_pfe_field ON photo_field_embeddings(field);
CREATE TABLE IF NOT EXISTS baseline_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    window_size INTEGER NOT NULL,
    step INTEGER NOT NULL,
    enable_merge INTEGER NOT NULL,
    merge_size INTEGER NOT NULL,
    merge_step INTEGER NOT NULL,
    text_model TEXT NOT NULL,
    built_at TEXT NOT NULL,
    photo_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    knowledge_id TEXT NOT NULL,
    model TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (knowledge_id, model)
);
"""

_PHOTO_COLUMNS = (
    "photo_id", "memory_id", "jpeg_path", "exif_time", "address_full", "address_nearest_poi",
    "address_admin_json", "objects", "environment", "activity", "caption",
    "text_blocks", "all_text", "fuzzy_time", "fuzzy_location", "people", "note",
)


_META_COLUMNS = (
    "window_size", "step", "enable_merge", "merge_size", "merge_step", "text_model", "built_at", "photo_count",
)


def insert_baseline_meta(
    conn: sqlite3.Connection,
    *,
    window_size: int,
    step: int,
    enable_merge: bool,
    merge_size: int,
    merge_step: int,
    text_model: str,
    photo_count: int,
    built_at: str | None = None,
) -> None:
    when = built_at or datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    conn.execute(
        f"INSERT INTO baseline_meta (id, {', '.join(_META_COLUMNS)}) VALUES (1, {', '.join('?' * len(_META_COLUMNS))})",
        (window_size, step, int(bool(enable_merge)), merge_size, merge_step, text_model, when, photo_count),
    )


def read_baseline_meta(path: Path) -> dict | None:
    """One build-config row, or None when the file, table, or row is missing."""
    if not path.is_file():
        return None
    with sqlite3.connect(path) as conn:
        found = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='baseline_meta'"
        ).fetchone()
        row = None
        if found:
            row = conn.execute(f"SELECT {', '.join(_META_COLUMNS)} FROM baseline_meta LIMIT 1").fetchone()
    if row is None:
        return None
    data = dict(zip(_META_COLUMNS, row))
    data["enable_merge"] = bool(data["enable_merge"])
    return data


def connect_baseline_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.executescript(BASELINE_DDL)
    return conn


def _memory_ids(value) -> list:
    return [value] if isinstance(value, str) else value if isinstance(value, list) else []


def insert_photo_info(conn: sqlite3.Connection, row: dict) -> None:
    values = dict(row, memory_id=str(row["photo_id"]), people="", note="")
    for key in ("objects", "text_blocks"):
        if isinstance(values.get(key), list):
            values[key] = json.dumps(values[key], ensure_ascii=False)
    conn.execute(
        f"INSERT INTO photo_info ({', '.join(_PHOTO_COLUMNS)}) VALUES ({', '.join('?' * len(_PHOTO_COLUMNS))})",
        [values.get(col) for col in _PHOTO_COLUMNS],
    )


def _multi_days(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        return int(value.strip().lower() in ("true", "1", "yes"))
    return int(value)


def insert_contexts(conn: sqlite3.Connection, contexts: list[dict]) -> None:
    for ctx in contexts:
        conn.execute(
            """
            INSERT INTO composite_contexts (
                stage, window_index, event_name, event_description, memory_ids_json,
                start_date, end_date, location, fuzzy_time, fuzzy_location, is_multi_days, importance
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ctx.get("_stage") or "window",
                ctx.get("_window_index"),
                ctx.get("event_name"),
                ctx.get("event_description"),
                json.dumps(_memory_ids(ctx.get("memory_ids")), ensure_ascii=False),
                ctx.get("start_date"),
                ctx.get("end_date"),
                ctx.get("location"),
                ctx.get("fuzzy_time"),
                ctx.get("fuzzy_location"),
                _multi_days(ctx.get("is_multi_days")),
                ctx.get("importance"),
            ),
        )


def insert_knowledge(conn: sqlite3.Connection, items: list[dict], *, run_id: str) -> None:
    rows = [(str(item.get("knowledge") or ""), item) for item in items]
    rows = [(text, item) for text, item in rows if text]
    titles = [text[:80] for text, _ in rows]
    summaries = [text for text, _ in rows]
    if rows and (skip_embedding() or os.getenv("DASHSCOPE_API_KEY")):
        title_vecs, summary_vecs = embed_texts(titles), embed_texts(summaries)
    else:
        title_vecs = summary_vecs = [None] * len(rows)
    now = datetime.now(timezone.utc).isoformat()
    for (text, item), title, tv, sv in zip(rows, titles, title_vecs, summary_vecs):
        payload = {
            "stage": item.get("_stage") or "window",
            "window_index": item.get("_window_index"),
            "memory_ids": _memory_ids(item.get("memory_ids")),
            "knowledge": text,
        }
        conn.execute(
            "INSERT INTO akb_knowledge VALUES (?, 'omniquery', ?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                title,
                text,
                json.dumps(payload, ensure_ascii=False),
                run_id,
                json.dumps(tv) if tv is not None else None,
                json.dumps(sv) if sv is not None else None,
                now,
                now,
            ),
        )
