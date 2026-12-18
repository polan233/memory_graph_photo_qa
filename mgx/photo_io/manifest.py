"""Run manifest read/write."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mgx.config import runs_root


def run_dir(run_id: str, *, data_root: Path | None = None) -> Path:
    return runs_root(data_root) / run_id


def manifest_path(run_id: str, *, data_root: Path | None = None) -> Path:
    return run_dir(run_id, data_root=data_root) / "run_manifest.json"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(run_id: str, manifest: dict[str, Any], *, data_root: Path) -> None:
    path = manifest_path(run_id, data_root=data_root)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def create_run(photo_paths: list[Path], *, data_root: Path) -> str:
    run_id = str(uuid.uuid4())
    base = run_dir(run_id, data_root=data_root)
    base.mkdir(parents=True, exist_ok=True)

    photos: list[dict[str, Any]] = []
    for idx, raw in enumerate(photo_paths, start=1):
        path = raw.expanduser().resolve()
        entry: dict[str, Any] = {
            "id": idx,
            "path": str(path),
        }
        if path.is_file():
            entry["sha256"] = _sha256_file(path)
        photos.append(entry)

    manifest = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "photo_count": len(photos),
        "photos": photos,
    }
    write_manifest(run_id, manifest, data_root=data_root)
    return run_id


def load_manifest(run_id: str, *, data_root: Path) -> dict[str, Any]:
    path = manifest_path(run_id, data_root=data_root)
    if not path.is_file():
        raise FileNotFoundError(f"Manifest not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))
