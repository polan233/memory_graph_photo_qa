"""Run the OmniQuery baseline over an existing mgx photo run and write baseline.db."""

from __future__ import annotations

from pathlib import Path

from mgx.baseline.info_extractor import extract_photo_info
from mgx.baseline.memories import info_to_memory, sort_memories
from mgx.baseline.store import (
    connect_baseline_db,
    insert_contexts,
    insert_knowledge,
    insert_photo_info,
)
from mgx.baseline.topic_extractor import extract_topics
from mgx.photo_io.db import connect_run_db
from mgx.photo_io.manifest import load_manifest, run_dir


def run_omniquery_baseline(
    run_id: str,
    *,
    data_root: Path,
    info_only: bool = False,
    invoke_info=None,
    invoke_text=None,
) -> dict:
    base = run_dir(run_id, data_root=data_root)
    manifest_paths = {p["id"]: p["path"] for p in load_manifest(run_id, data_root=data_root)["photos"]}
    run_conn = connect_run_db(base / "run.db")
    photos = run_conn.execute("SELECT * FROM photos ORDER BY id").fetchall()
    run_conn.close()

    db_path = base / "baseline.db"
    db_path.unlink(missing_ok=True)
    conn = connect_baseline_db(db_path)

    memories = []
    for photo in photos:
        photo_id = photo["id"]
        jpeg_path = photo["jpeg_path"] or manifest_paths[photo_id]
        info = extract_photo_info(jpeg_path, invoke=invoke_info)
        insert_photo_info(
            conn,
            {
                "photo_id": photo_id,
                "jpeg_path": jpeg_path,
                "exif_time": photo["exif_time"],
                "address_full": photo["address_full"],
                "address_nearest_poi": photo["address_nearest_poi"],
                "address_admin_json": photo["address_admin_json"],
                **info,
            },
        )
        memories.append(
            info_to_memory(info, photo_id=photo_id, exif_time=photo["exif_time"], address_full=photo["address_full"])
        )
    conn.commit()

    context_count = knowledge_count = 0
    if not info_only:
        merged = False

        def tracked_text(prompt):
            nonlocal merged
            response = invoke_text(prompt)
            merged = merged or bool((response.get("json") or {}).get("can_merge"))
            return response

        result = extract_topics(sort_memories(memories), invoke=tracked_text)
        stage = "merged" if merged else "window"
        insert_contexts(conn, result["composite_contexts"], stage=stage)
        insert_knowledge(conn, result["knowledge"], stage=stage, run_id=run_id)
        conn.commit()
        context_count = len(result["composite_contexts"])
        knowledge_count = len(result["knowledge"])
    conn.close()
    return {
        "run_id": run_id,
        "photo_count": len(photos),
        "context_count": context_count,
        "knowledge_count": knowledge_count,
        "db_path": str(db_path),
    }
