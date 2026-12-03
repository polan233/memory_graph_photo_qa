"""Run the OmniQuery baseline over an existing mgx photo run and write baseline.db."""

from __future__ import annotations

from pathlib import Path

from mgx.baseline.memories import info_to_memory, sort_memories
from mgx.baseline.store import (
    connect_baseline_db,
    insert_baseline_meta,
    insert_contexts,
    insert_knowledge,
    insert_photo_info,
)
from mgx.baseline.topic_extractor import TopicExtractorConfig, extract_topics
from mgx.llm import topic_text_model
from mgx.photo_io.db import connect_run_db
from mgx.photo_io.manifest import load_manifest, run_dir
from mgx.vlm.cache import load_vlm, vlm_cache_dir
from mgx.vlm.extractor import GROUP_FIELDS, missing_groups

INFO_FIELDS = tuple(field for fields in GROUP_FIELDS.values() for field in fields)


def run_omniquery_baseline(
    run_id: str,
    *,
    data_root: Path,
    info_only: bool = False,
    invoke_text=None,
    limit: int | None = None,
) -> dict:
    base = run_dir(run_id, data_root=data_root)
    manifest_paths = {p["id"]: p["path"] for p in load_manifest(run_id, data_root=data_root)["photos"]}
    run_conn = connect_run_db(base / "run.db")
    photos = run_conn.execute("SELECT * FROM photos ORDER BY id LIMIT ?", (-1 if limit is None else limit,)).fetchall()
    run_conn.close()

    vlm_dir = vlm_cache_dir(run_id, data_root)
    infos = {photo["id"]: load_vlm(vlm_dir, photo["id"]) for photo in photos}
    incomplete = [photo_id for photo_id, info in infos.items() if missing_groups(info)]
    if incomplete:
        raise RuntimeError(f"VLM cache incomplete for photo ids {incomplete}; run the vlm_semantics phase first")

    db_path = base / "baseline.db"
    db_path.unlink(missing_ok=True)
    conn = connect_baseline_db(db_path)

    memories = []
    for photo in photos:
        photo_id = photo["id"]
        info = {field: infos[photo_id][field] for field in INFO_FIELDS}
        insert_photo_info(
            conn,
            {
                "photo_id": photo_id,
                "jpeg_path": photo["jpeg_path"] or manifest_paths[photo_id],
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

    config = TopicExtractorConfig()
    context_count = knowledge_count = 0
    if not info_only:
        result = extract_topics(sort_memories(memories), invoke=invoke_text, config=config)
        insert_contexts(conn, result["composite_contexts"])
        insert_knowledge(conn, result["knowledge"], run_id=run_id)
        context_count = len(result["composite_contexts"])
        knowledge_count = len(result["knowledge"])
    else:
        config.enable_merge = False
    insert_baseline_meta(
        conn,
        window_size=config.window_size,
        step=config.step,
        enable_merge=config.enable_merge,
        merge_size=config.merge_size,
        merge_step=config.merge_step,
        text_model=topic_text_model(),
        photo_count=len(photos),
    )
    conn.commit()
    conn.close()
    return {
        "run_id": run_id,
        "photo_count": len(photos),
        "context_count": context_count,
        "knowledge_count": knowledge_count,
        "db_path": str(db_path),
    }
