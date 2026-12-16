"""Photo info extraction shared by the memory graph and the OmniQuery baseline: four VLM calls."""

from __future__ import annotations

import base64
import mimetypes
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.concurrency import thread_map
from mgx.vlm.prompts import ENVIRONMENT_PROMPT, OBJECTS_PROMPT, OCR_PROMPT, SHARED_PROMPT

MAX_OBJECTS = 20

GROUP_FIELDS = {
    "shared": ("caption", "activity", "fuzzy_time", "fuzzy_location"),
    "objects": ("objects",),
    "environment": ("environment",),
    "ocr": ("text_blocks", "all_text"),
}
_GROUP_PROMPTS = {
    "shared": SHARED_PROMPT,
    "objects": OBJECTS_PROMPT,
    "environment": ENVIRONMENT_PROMPT,
    "ocr": OCR_PROMPT,
}

Invoke = Callable[[str, Path, str], Optional[Any]]


def vlm_model() -> str:
    return os.getenv("MGX_VLM_MODEL", "deepseek-v4.1-flash")


def ocr_model() -> str:
    return os.getenv("MGX_OCR_MODEL", "qwen-vl-ocr")


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _strings(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(s.strip() for s in raw if isinstance(s, str) and s.strip()))


def normalize_objects(raw, limit: int = MAX_OBJECTS) -> list[str]:
    return _strings(raw)[:limit]


def ocr_fields(text: str) -> dict:
    blocks = [line.strip() for line in text.splitlines() if line.strip()]
    return {"text_blocks": blocks, "all_text": "\n".join(blocks)}


def _parse_group(group: str, data: dict) -> dict:
    if group == "objects":
        return {"objects": normalize_objects(data.get("objects"))}
    if group == "ocr":
        return {"text_blocks": _strings(data.get("text_blocks")), "all_text": _text(data.get("all_text"))}
    return {field: _text(data.get(field)) for field in GROUP_FIELDS[group]}


def _group_done(cached: dict, group: str) -> bool:
    if not all(field in cached for field in GROUP_FIELDS[group]):
        return False
    return group != "objects" or isinstance(cached["objects"], list)


def missing_groups(cached: dict) -> list[str]:
    return [group for group in GROUP_FIELDS if not _group_done(cached, group)]


def extract_missing(image_path: Path, cached: dict, *, invoke: Invoke) -> dict:
    """Run only the calls whose fields are absent, concurrently; a failed call leaves its fields absent."""
    groups = missing_groups(cached)
    replies = thread_map(
        lambda group: invoke(_GROUP_PROMPTS[group], image_path, ocr_model() if group == "ocr" else vlm_model()),
        groups,
    )
    out = dict(cached)
    for group, data in zip(groups, replies):
        if group == "ocr" and isinstance(data, str):
            data = ocr_fields(data)
        if isinstance(data, dict) and all(field in data for field in GROUP_FIELDS[group]):
            out.update(_parse_group(group, data))
    return out


def _data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


@lru_cache(maxsize=None)
def _engine(model: str):
    from mgx.llm import QwenEngine

    return QwenEngine(model_name=model, max_retries=0)


def default_invoke(prompt: str, image_path: Path, model: str) -> Optional[Any]:
    from mgx.llm import invoke_json_with_backoff, invoke_text_with_backoff

    call = invoke_text_with_backoff if prompt == OCR_PROMPT else invoke_json_with_backoff
    return call(_engine(model), prompt, image=_data_url(Path(image_path)))
