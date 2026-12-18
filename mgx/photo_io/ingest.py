"""Ingest manifest photos into run.db with EXIF, JPEG cache, embeddings."""

from __future__ import annotations

import json
from pathlib import Path

from mgx.concurrency import max_workers, thread_map
from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.photo_io.db import connect_run_db, count_photos, upsert_photo
from mgx.photo_io.dedup import PHOTO_DEDUP_THRESHOLD, deduplicate_embeddings
from mgx.photo_io.embedding import embedding_json_for_jpeg
from mgx.photo_io.exif_meta import extract_photo_metadata
from mgx.photo_io.jpeg_cache import ensure_jpeg_preview
from mgx.photo_io.manifest import load_manifest, run_dir, write_manifest


def _cache_jpeg_dir(run_id: str, *, data_root: Path) -> Path:
    if CACHE_ROOT_PATH is not None:
        return CACHE_ROOT_PATH / run_id / "cache" / "jpeg"
    return run_dir(run_id, data_root=data_root) / "cache" / "jpeg"


def ingest_run(run_id: str, *, data_root: Path | None = None) -> dict:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    manifest = load_manifest(run_id, data_root=root)
    base = run_dir(run_id, data_root=root)
    run_db_path = base / "run.db"
    jpeg_dir = _cache_jpeg_dir(run_id, data_root=root)

    def prepare(entry: dict) -> tuple[Path, dict, Path, str | None]:
        source = Path(entry["path"]).expanduser().resolve()
        meta = extract_photo_metadata(source)
        jpeg_path = ensure_jpeg_preview(source, jpeg_dir)
        return source, meta, jpeg_path, embedding_json_for_jpeg(jpeg_path)

    entries = manifest.get("photos") or []
    prepared = thread_map(prepare, entries, workers=max_workers("MGX_INGEST_CONCURRENCY", 3))
    kept_ids, duplicates = deduplicate_embeddings(
        [
            (
                int(entry["id"]),
                json.loads(emb_json) if emb_json else None,
            )
            for entry, (_source, _meta, _jpeg_path, emb_json) in zip(entries, prepared)
        ]
    )
    kept = set(kept_ids)
    paths = {int(entry["id"]): entry["path"] for entry in entries}
    duplicates = [{**item, "path": paths[item["photo_id"]]} for item in duplicates]

    conn = connect_run_db(run_db_path)
    try:
        for entry, (source, meta, jpeg_path, emb_json) in zip(entries, prepared):
            if int(entry["id"]) not in kept:
                continue
            upsert_photo(
                conn,
                photo_id=int(entry["id"]),
                path=str(source),
                jpeg_path=str(jpeg_path),
                exif_time=meta.get("exif_time"),
                address_full=meta.get("address_full"),
                address_nearest_poi=meta.get("address_nearest_poi"),
                address_admin_json=meta.get("address_admin_json"),
                gps_lat=meta.get("gps_lat"),
                gps_lon=meta.get("gps_lon"),
                embedding_json=emb_json,
            )
        conn.commit()
        photo_count = count_photos(conn)
    finally:
        conn.close()

    previous = manifest.get("deduplication") or {}
    report_path = base / "dedup.json"
    if duplicates or not previous:
        input_count = int(previous.get("input_photo_count") or len(entries))
        previous_duplicates = []
        if report_path.is_file():
            previous_duplicates = json.loads(report_path.read_text(encoding="utf-8")).get("duplicates") or []
        all_duplicates = [*previous_duplicates, *duplicates]
        summary = {
            "threshold": PHOTO_DEDUP_THRESHOLD,
            "input_photo_count": input_count,
            "duplicate_count": len(all_duplicates),
            "report": "dedup.json",
        }
        report_path.write_text(
            json.dumps(
                {
                    "threshold": PHOTO_DEDUP_THRESHOLD,
                    "embedding_model": "tongyi-embedding-vision-flash",
                    "input_photo_count": input_count,
                    "kept_photo_ids": kept_ids,
                    "duplicates": all_duplicates,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    else:
        summary = previous

    manifest["photos"] = [entry for entry in entries if int(entry["id"]) in kept]
    manifest["photo_count"] = len(kept_ids)
    manifest["deduplication"] = summary
    write_manifest(run_id, manifest, data_root=root)
    return {"photo_count": photo_count, "duplicate_count": len(duplicates), "run_db": str(run_db_path)}
