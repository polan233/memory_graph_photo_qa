"""Run the OmniQuery baseline over an existing mgx photo run and write baseline.db."""

from __future__ import annotations

import json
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


def _photo_info(cache_dir: Path, photo_id: int, jpeg_path: str, invoke_info) -> dict:
    cache_file = cache_dir / f"{photo_id}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    info = extract_photo_info(jpeg_path, invoke=invoke_info)
    cache_file.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return info


def run_omniquery_baseline(
    run_id: str,
    *,
    data_root: Path,
    info_only: bool = False,
    invoke_info=None,
    invoke_text=None,
    limit: int | None = None,
) -> dict:
    base = run_dir(run_id, data_root=data_root)
    manifest_paths = {p["id"]: p["path"] for p in load_manifest(run_id, data_root=data_root)["photos"]}
    run_conn = connect_run_db(base / "run.db")
    photos = run_conn.execute("SELECT * FROM photos ORDER BY id LIMIT ?", (-1 if limit is None else limit,)).fetchall()
    run_conn.close()

    db_path = base / "baseline.db"
    db_path.unlink(missing_ok=True)
    conn = connect_baseline_db(db_path)

    cache_dir = base / "cache" / "omniquery_info"
    cache_dir.mkdir(parents=True, exist_ok=True)

    memories = []
    for photo in photos:
        photo_id = photo["id"]
        jpeg_path = photo["jpeg_path"] or manifest_paths[photo_id]
        info = _photo_info(cache_dir, photo_id, jpeg_path, invoke_info)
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
        conn.commit()
        memories.append(
            info_to_memory(info, photo_id=photo_id, exif_time=photo["exif_time"], address_full=photo["address_full"])
        )

    context_count = knowledge_count = 0
    if not info_only:
        result = extract_topics(sort_memories(memories), invoke=invoke_text)
        insert_contexts(conn, result["composite_contexts"])
        insert_knowledge(conn, result["knowledge"], run_id=run_id)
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
