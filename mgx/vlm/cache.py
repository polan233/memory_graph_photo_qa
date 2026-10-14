"""Per-photo VLM cache: `cache/vlm/<photo_id>.json`, shared by the graph and the baseline."""

from __future__ import annotations

import json
from pathlib import Path

from mgx.config import CACHE_ROOT_PATH
from mgx.photo_io.manifest import run_dir


def vlm_cache_dir(run_id: str, data_root: Path) -> Path:
    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else run_dir(run_id, data_root=data_root)
    return base / "cache" / "vlm"


def load_vlm(cache_dir: Path, photo_id: int) -> dict:
    path = cache_dir / f"{photo_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_vlm(cache_dir: Path, photo_id: int, data: dict) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / f"{photo_id}.json").write_text(
        json.dumps({**data, "photo_id": photo_id}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
