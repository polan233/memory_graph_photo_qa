"""Single-call VLM extractor for photo semantics (caption/activity/time/location/objects)."""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from mgx.vlm.prompts import get_ai_semantics_prompt

logger = logging.getLogger(__name__)

MAX_OBJECTS = 20


class PipelineSemantics(NamedTuple):
    caption: str
    activity: str
    fuzzy_time: str
    fuzzy_location: str
    objects: list[str]


EMPTY_SEMANTICS = PipelineSemantics("", "", "", "", [])


def normalize_objects(raw, limit: int = MAX_OBJECTS) -> list[str]:
    """Strip, drop blanks, dedupe (order-preserving), cap at `limit`."""
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        text = str(item).strip() if item is not None else ""
        if text and text not in seen:
            seen.add(text)
            out.append(text)
            if len(out) >= limit:
                break
    return out


def _extract_json(text: str) -> str:
    stripped = text.strip()
    match = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    idx = stripped.rfind("}")
    return stripped[: idx + 1] if idx >= 0 else stripped


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def parse_semantics(raw: str) -> PipelineSemantics:
    try:
        data = json.loads(_extract_json(raw))
        return PipelineSemantics(
            caption=_text(data.get("caption")),
            activity=_text(data.get("activity")),
            fuzzy_time=_text(data.get("fuzzy_time")),
            fuzzy_location=_text(data.get("fuzzy_location")),
            objects=normalize_objects(data.get("objects")),
        )
    except (ValueError, AttributeError):
        logger.warning("VLM semantics JSON parse failed")
        return EMPTY_SEMANTICS


def _data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


@lru_cache(maxsize=1)
def _client():
    from openai import OpenAI

    return OpenAI(
        api_key=os.getenv("DASHSCOPE_API_KEY"),
        base_url=os.getenv(
            "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ),
    )


def extract_for_photo(path: Path | str, *, locale: str = "zh") -> PipelineSemantics:
    """Call the VLM on a local image; returns EMPTY_SEMANTICS on client/API/parse failure."""
    try:
        resp = _client().chat.completions.create(
            model=os.getenv("MGX_VLM_MODEL", "qwen3.7-plus"),
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": get_ai_semantics_prompt(locale)},
                    {"type": "image_url", "image_url": {"url": _data_url(Path(path))}},
                ],
            }],
            temperature=0.3,
            max_tokens=768,
        )
    except Exception:
        logger.warning("VLM call failed for %s", path, exc_info=True)
        return EMPTY_SEMANTICS
    return parse_semantics(resp.choices[0].message.content or "")
