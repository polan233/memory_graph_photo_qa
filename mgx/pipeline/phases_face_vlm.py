"""Pipeline phases: face detection and VLM semantics, writing run cache artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from mgx.concurrency import thread_map
from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.media.face import detect_faces
from mgx.photo_io.db import connect_run_db, insert_faces
from mgx.photo_io.manifest import run_dir
from mgx.vlm.cache import load_vlm, save_vlm, vlm_cache_dir
from mgx.vlm.extractor import Invoke, default_invoke, extract_missing, missing_groups


def _cache_dir(run_id: str, sub: str, data_root: Path) -> Path:
    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else run_dir(run_id, data_root=data_root)
    path = base / "cache" / sub
    path.mkdir(parents=True, exist_ok=True)
    return path


def _photos(run_id: str, data_root: Path):
    conn = connect_run_db(run_dir(run_id, data_root=data_root) / "run.db")
    rows = conn.execute("SELECT id, path, jpeg_path FROM photos ORDER BY id").fetchall()
    return conn, rows


def _image_path(row) -> Path:
    return Path(row["jpeg_path"] or row["path"])


def run_face_detect(run_id: str, *, data_root: Path | None = None) -> dict:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    out_dir = _cache_dir(run_id, "faces", root)
    conn, rows = _photos(run_id, root)
    face_count = 0
    try:
        for row in rows:
            faces = detect_faces(_image_path(row))
            (out_dir / f"{row['id']}.json").write_text(
                json.dumps({"photo_id": row["id"], "faces": faces}, ensure_ascii=False),
                encoding="utf-8",
            )
            insert_faces(conn, row["id"], faces)
            face_count += len(faces)
        conn.commit()
    finally:
        conn.close()
    return {"photo_count": len(rows), "face_count": face_count}


def run_vlm_semantics(run_id: str, *, data_root: Path | None = None, invoke: Invoke = default_invoke) -> dict:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    out_dir = vlm_cache_dir(run_id, root)
    conn, rows = _photos(run_id, root)
    conn.close()

    def extract(row) -> bool:
        cached = load_vlm(out_dir, row["id"])
        if missing_groups(cached):
            merged = extract_missing(_image_path(row), cached, invoke=invoke)
            if merged != cached:
                save_vlm(out_dir, row["id"], merged)
            cached = merged
        return not missing_groups(cached)

    done = sum(thread_map(extract, rows))
    return {"photo_count": len(rows), "done": done, "failed": len(rows) - done}
