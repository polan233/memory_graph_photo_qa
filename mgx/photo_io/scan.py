"""Scan local directories or file lists for photos."""

from __future__ import annotations

import json
import random
from pathlib import Path

PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic"}


def _is_photo_path(path: Path) -> bool:
    if not path.is_file():
        return False
    name = path.name
    if name.startswith("._") or name.startswith("."):
        return False
    return path.suffix.lower() in PHOTO_EXTENSIONS


def _paths_from_list_file(list_path: Path) -> list[Path]:
    text = list_path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if list_path.suffix.lower() == ".json":
        raw = json.loads(text)
        if isinstance(raw, list):
            return [Path(p).expanduser().resolve() for p in raw]
        raise ValueError(f"JSON photo list must be an array: {list_path}")
    return [
        Path(line.strip()).expanduser().resolve()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def scan_photos(
    *,
    photo_dir: Path | None = None,
    photo_list: Path | None = None,
    limit: int | None = None,
    seed: int | None = None,
) -> list[Path]:
    if photo_dir is not None and photo_list is not None:
        raise ValueError("Specify at most one of photo_dir or photo_list")
    if photo_dir is None and photo_list is None:
        raise ValueError("photo_dir or photo_list is required")

    if photo_list is not None:
        candidates = [p for p in _paths_from_list_file(photo_list) if _is_photo_path(p)]
    else:
        root = photo_dir.expanduser().resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Photo directory not found: {root}")
        candidates = sorted(
            p.resolve()
            for p in root.rglob("*")
            if _is_photo_path(p)
        )

    if limit is not None:
        if limit < 0:
            raise ValueError("limit must be non-negative")
        if limit < len(candidates):
            rng = random.Random(seed)
            candidates = rng.sample(candidates, limit)

    return candidates
