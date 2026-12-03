"""Crop a face JPEG using the pixel box stored at detection time."""

from __future__ import annotations

import json
import math
import sqlite3
from io import BytesIO
from pathlib import Path

from PIL import Image

from mgx.photo_io.manifest import run_dir

FACE_CROP_MARGIN = 0.4


def crop_box(bbox, size, *, margin: float = FACE_CROP_MARGIN):
    """Pixel box (left, top, right, bottom) after clamping and padding. None if empty."""
    width, height = size
    x1, y1, x2, y2 = (float(v) for v in bbox)
    x1 = min(max(0.0, x1), float(width))
    x2 = min(max(0.0, x2), float(width))
    y1 = min(max(0.0, y1), float(height))
    y2 = min(max(0.0, y2), float(height))
    if x2 <= x1 or y2 <= y1:
        return None
    pad = margin * max(x2 - x1, y2 - y1)
    left = max(0, math.floor(x1 - pad))
    top = max(0, math.floor(y1 - pad))
    right = min(int(width), math.ceil(x2 + pad))
    bottom = min(int(height), math.ceil(y2 + pad))
    if right <= left or bottom <= top:
        return None
    return (left, top, right, bottom)


def crop_face_jpeg(path: Path, bbox, *, margin: float = FACE_CROP_MARGIN) -> bytes | None:
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        box = crop_box(bbox, rgb.size, margin=margin)
        if box is None:
            return None
        buf = BytesIO()
        rgb.crop(box).save(buf, format="JPEG", quality=85)
        return buf.getvalue()


def _bbox(raw: str):
    parsed = json.loads(raw)
    if not isinstance(parsed, list) or len(parsed) != 4:
        return None
    if not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in parsed):
        return None
    return [float(value) for value in parsed]


def face_jpeg_bytes(run_id: str, unit_id: int, data_root: Path) -> bytes | None:
    base = run_dir(run_id, data_root=data_root)
    graph_path = base / "graph.db"
    if not graph_path.is_file():
        return None
    graph = sqlite3.connect(f"file:{graph_path}?mode=ro", uri=True)
    graph.row_factory = sqlite3.Row
    row = graph.execute(
        "SELECT photo_id, unit_type, bbox_json FROM context_visual_units WHERE id=?",
        (int(unit_id),),
    ).fetchone()
    graph.close()
    if row is None or row["unit_type"] != "face" or not row["bbox_json"] or row["photo_id"] is None:
        return None
    bbox = _bbox(row["bbox_json"])
    if bbox is None:
        return None
    db_path = base / "run.db"
    if not db_path.is_file():
        return None
    run = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    run.row_factory = sqlite3.Row
    photo = run.execute(
        "SELECT jpeg_path FROM photos WHERE id=?",
        (int(row["photo_id"]),),
    ).fetchone()
    run.close()
    if photo is None or not photo["jpeg_path"]:
        return None
    path = Path(photo["jpeg_path"])
    if not path.is_file():
        return None
    return crop_face_jpeg(path, bbox)
