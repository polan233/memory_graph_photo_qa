"""Ingest manifest photos into run.db with EXIF, JPEG cache, embeddings."""

from __future__ import annotations

import json
from pathlib import Path

from mgx.concurrency import max_workers, thread_map
from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.photo_io.db import connect_run_db, count_photos, upsert_photo
from mgx.photo_io.embedding import embedding_json_for_jpeg
from mgx.photo_io.exif_meta import extract_photo_metadata
from mgx.photo_io.jpeg_cache import ensure_jpeg_preview
from mgx.photo_io.manifest import load_manifest, run_dir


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

    conn = connect_run_db(run_db_path)
    try:
        for entry, (source, meta, jpeg_path, emb_json) in zip(entries, prepared):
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

    return {"photo_count": photo_count, "run_db": str(run_db_path)}
