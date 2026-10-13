"""SQLite schema for per-run photo metadata."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

PHOTOS_DDL = """
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    jpeg_path TEXT,
    exif_time TEXT,
    address_full TEXT,
    address_nearest_poi TEXT,
    embedding_json TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);
"""

FACES_DDL = """
CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES photos(id),
    bbox_json TEXT NOT NULL,
    score REAL NOT NULL,
    landmarks_json TEXT,
    embedding_json TEXT
);
"""


def connect_run_db(run_db_path: Path) -> sqlite3.Connection:
    run_db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(run_db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(PHOTOS_DDL + FACES_DDL)
    return conn


def upsert_photo(
    conn: sqlite3.Connection,
    *,
    photo_id: int,
    path: str,
    jpeg_path: str | None,
    exif_time: str | None,
    address_full: str | None,
    address_nearest_poi: str | None,
    embedding_json: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO photos (
            id, path, jpeg_path, exif_time, address_full,
            address_nearest_poi, embedding_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(path) DO UPDATE SET
            jpeg_path=excluded.jpeg_path,
            exif_time=excluded.exif_time,
            address_full=excluded.address_full,
            address_nearest_poi=excluded.address_nearest_poi,
            embedding_json=excluded.embedding_json
        """,
        (
            photo_id,
            path,
            jpeg_path,
            exif_time,
            address_full,
            address_nearest_poi,
            embedding_json,
        ),
    )


def count_photos(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS c FROM photos").fetchone()
    return int(row["c"])


def insert_faces(conn: sqlite3.Connection, photo_id: int, faces: list[dict]) -> None:
    """Replace the faces of one photo."""
    conn.execute("DELETE FROM faces WHERE photo_id = ?", (photo_id,))
    conn.executemany(
        "INSERT INTO faces (photo_id, bbox_json, score, landmarks_json, embedding_json)"
        " VALUES (?, ?, ?, ?, ?)",
        [
            (
                photo_id,
                json.dumps(f["bbox"]),
                f["score"],
                json.dumps(f.get("landmarks")),
                json.dumps(f.get("embedding")),
            )
            for f in faces
        ],
    )
