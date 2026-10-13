"""Sync run.db face embeddings into graph.db `context_visual_units` (face only) for consolidation."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

FACE_EMBED_MODEL = "stored"


def sync_face_units(graph_conn: sqlite3.Connection, run_db_path: Path) -> int:
    """Replace face visual units; `source_id` = run.db face id (matches person_edge face ids)."""
    graph_conn.execute("DELETE FROM context_visual_units WHERE unit_type='face'")
    node_by_photo = {
        r["photo_id"]: r["id"]
        for r in graph_conn.execute("SELECT id, photo_id FROM nodes WHERE type='memory'")
    }
    run_conn = sqlite3.connect(str(run_db_path))
    run_conn.row_factory = sqlite3.Row
    faces = run_conn.execute(
        "SELECT id, photo_id, bbox_json, embedding_json FROM faces WHERE embedding_json IS NOT NULL"
    ).fetchall()
    run_conn.close()

    now = datetime.now(timezone.utc).isoformat()
    count = 0
    for face in faces:
        node_id = node_by_photo.get(face["photo_id"])
        if node_id is None:
            continue
        cur = graph_conn.execute(
            "INSERT INTO context_visual_units (node_id, photo_id, unit_type, source_id, bbox_json, created_at)"
            " VALUES (?, ?, 'face', ?, ?, ?)",
            (node_id, face["photo_id"], str(face["id"]), face["bbox_json"], now),
        )
        graph_conn.execute(
            "INSERT INTO context_visual_embeddings (visual_unit_id, model, embedding_json, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (cur.lastrowid, FACE_EMBED_MODEL, face["embedding_json"], now),
        )
        count += 1
    graph_conn.commit()
    return count
