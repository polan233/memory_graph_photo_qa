"""Image embedding via DashScope (optional skip for tests)."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import time
from pathlib import Path
from typing import Callable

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


def embed_jpeg_path(
    jpeg_path: Path,
    *,
    max_attempts: int = 10,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    max_wait: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> list[float] | None:
    """Vector, or None; only call exceptions and HTTP 429/5xx are retried."""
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

    from mgx.concurrency import backoff_delay

    data_url = _file_to_data_url(jpeg_path)
    last_error = ""
    waited = 0.0
    for attempt in range(max_attempts):
        if attempt:
            delay = backoff_delay(
                attempt - 1, base_delay=base_delay, max_delay=max_delay, waited=waited, max_wait=max_wait
            )
            if delay is None:
                break
            sleep(delay)
            waited += delay
        try:
            resp = dashscope.MultiModalEmbedding.call(
                api_key=api_key,
                model="tongyi-embedding-vision-flash",
                input=[{"image": data_url}],
            )
        except Exception as exc:
            last_error = repr(exc)
            continue
        status = f"status {resp.status_code} {resp.code}: {resp.message}"
        if resp.status_code == 429 or resp.status_code >= 500:
            last_error = status
            continue
        if resp.status_code != 200:
            logger.warning("DashScope embedding failed for %s (%s)", jpeg_path, status)
            return None
        embeddings = (resp.output or {}).get("embeddings") or []
        vec = embeddings[0].get("embedding") if embeddings else None
        if not vec:
            logger.warning("DashScope embedding returned no vector for %s", jpeg_path)
            return None
        return [float(v) for v in vec]
    logger.warning("DashScope embedding gave up on %s after %d attempts (%s)", jpeg_path, max_attempts, last_error)
    return None


def embedding_json_for_jpeg(jpeg_path: Path) -> str | None:
    vec = embed_jpeg_path(jpeg_path)
    if vec is None:
        return None
    return json.dumps(vec, ensure_ascii=False)
