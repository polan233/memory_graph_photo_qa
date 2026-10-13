"""Per-field photo info extraction through an injected LLM invoke."""

from __future__ import annotations

import os
from typing import Any

from mgx.baseline.info_prompts import (
    EXTRACT_ACTIVITY_PROMPT,
    EXTRACT_CAPTION_PROMPT,
    EXTRACT_EMOTION_PROMPT,
    EXTRACT_ENVIRONMENT_PROMPT,
    EXTRACT_FUZZY_TIME_LOCATION_PROMPT,
    EXTRACT_OBJECTS_PROMPT,
    EXTRACT_TEXT_OCR_PROMPT,
)


def _payload(response: Any) -> dict:
    if not isinstance(response, dict):
        return {}
    data = response.get("json")
    return data if isinstance(data, dict) else {}


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def extract_photo_info(image_path: str, *, invoke) -> dict:
    image_model = os.getenv("INFO_IMAGE_MODEL", "qwen-vl-plus")
    ocr_model = os.getenv("INFO_OCR_MODEL", "qwen-vl-ocr")

    objects_value = _payload(invoke(EXTRACT_OBJECTS_PROMPT, image_path, image_model)).get("objects")
    if isinstance(objects_value, list):
        objects_value = "\n".join(obj for obj in objects_value if isinstance(obj, str))

    environment = _payload(invoke(EXTRACT_ENVIRONMENT_PROMPT, image_path, image_model)).get("environment")
    activity = _payload(invoke(EXTRACT_ACTIVITY_PROMPT, image_path, image_model)).get("activity")
    emotion = _payload(invoke(EXTRACT_EMOTION_PROMPT, image_path, image_model)).get("emotion")
    caption = _payload(invoke(EXTRACT_CAPTION_PROMPT, image_path, image_model)).get("caption")

    ocr = _payload(invoke(EXTRACT_TEXT_OCR_PROMPT, image_path, ocr_model))
    text_blocks = ocr.get("text_blocks")
    if isinstance(text_blocks, list):
        text_blocks = [block for block in text_blocks if isinstance(block, str)]
    else:
        text_blocks = []

    fuzzy = _payload(invoke(EXTRACT_FUZZY_TIME_LOCATION_PROMPT, image_path, image_model))
    return {
        "objects": _text(objects_value),
        "environment": _text(environment),
        "activity": _text(activity),
        "emotion": _text(emotion),
        "caption": _text(caption),
        "text_blocks": text_blocks,
        "all_text": _text(ocr.get("all_text")),
        "fuzzy_time": _text(fuzzy.get("fuzzy_time")),
        "fuzzy_location": _text(fuzzy.get("fuzzy_location")),
    }
