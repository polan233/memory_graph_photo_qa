"""InsightFace detection (minimal port of memory_agent PeopleMarker; no clustering/store)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


@lru_cache(maxsize=1)
def _face_app():
    from insightface.app import FaceAnalysis

    kwargs = {"name": "buffalo_l", "providers": ["CPUExecutionProvider"]}
    if os.getenv("MGX_INSIGHTFACE_ROOT"):
        kwargs["root"] = os.environ["MGX_INSIGHTFACE_ROOT"]
    app = FaceAnalysis(**kwargs)
    app.prepare(ctx_id=0, det_size=(640, 640))
    return app


def _load_bgr(path: Path) -> np.ndarray:
    frame = cv2.imread(str(path))
    if frame is not None:
        return frame
    rgb = np.array(Image.open(path).convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def detect_faces(path: Path | str) -> list[dict]:
    """Return faces passing score and relative-size filters as JSON-able dicts."""
    min_score = float(os.getenv("MIN_FACE_SCORE", 0.7))
    min_rel = float(os.getenv("MIN_FACE_REL_SIZE", 0.05))
    frame = _load_bgr(Path(path))
    short_edge = max(1, min(frame.shape[:2]))
    out: list[dict] = []
    for face in _face_app().get(frame) or []:
        score = float(face.det_score)
        bbox = [float(x) for x in face.bbox]
        if score < min_score:
            continue
        if min(bbox[2] - bbox[0], bbox[3] - bbox[1]) / short_edge < min_rel:
            continue
        out.append({
            "bbox": bbox,
            "score": score,
            "landmarks": [[float(v) for v in p] for p in face.kps],
            "embedding": [float(v) for v in face.embedding],
        })
    return out
