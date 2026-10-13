"""Image embedding via DashScope (optional skip for tests)."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
from pathlib import Path

from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

_warned_missing_dashscope_key = False


def skip_embedding() -> bool:
    return str(os.getenv("MGX_SKIP_EMBEDDING", "")).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _file_to_data_url(jpeg_path: Path) -> str:
    data = jpeg_path.read_bytes()
    b64 = base64.b64encode(data).decode("utf-8")
    return f"data:image/jpeg;base64,{b64}"


def embed_jpeg_path(jpeg_path: Path) -> list[float] | None:
    if skip_embedding():
        return None
    api_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not api_key:
        global _warned_missing_dashscope_key
        if not _warned_missing_dashscope_key:
            logger.warning(
                "DASHSCOPE_API_KEY is unset; photo embeddings will be NULL. "
                "Set the key for real ingest, or MGX_SKIP_EMBEDDING=1 to silence this in tests."
            )
            _warned_missing_dashscope_key = True
        return None

    import dashscope

    data_url = _file_to_data_url(jpeg_path)
    resp = dashscope.MultiModalEmbedding.call(
        api_key=api_key,
        model="tongyi-embedding-vision-flash",
        input=[{"image": data_url}],
    )
    if resp.status_code != 200:
        raise RuntimeError(f"DashScope embedding failed: {getattr(resp, 'message', resp)}")
    embeddings = (resp.output or {}).get("embeddings") or []
    if not embeddings:
        raise RuntimeError("DashScope embedding empty response")
    vec = embeddings[0].get("embedding")
    if not vec:
        raise RuntimeError("DashScope embedding missing vector")
    return [float(v) for v in vec]


def embedding_json_for_jpeg(jpeg_path: Path) -> str | None:
    vec = embed_jpeg_path(jpeg_path)
    if vec is None:
        return None
    return json.dumps(vec, ensure_ascii=False)
