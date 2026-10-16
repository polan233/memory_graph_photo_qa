"""Shared answer step: one multimodal call over a method's retrieved photos and knowledge."""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Any, Callable, Optional

from PIL import Image, ImageOps

from mgx.ask.plan import ask_model
from mgx.llm import QwenEngine, invoke_text_with_backoff

MAX_IMAGE_SIDE = 1024
_PHOTO_REF = re.compile(r"\[P(\d+)\]")
_KNOWLEDGE_REF = re.compile(r"\[K(\d+)\]")

ANSWER_PROMPT = """你是用户的个人照片记忆助手。下面是为这个问题检索到的照片和知识。照片图像按「照片」列表的顺序附在后面；标了「无图像」的照片只有文字。

只根据这些照片和知识回答用户的问题。用 [P照片编号]、[K知识编号] 标注每个结论的依据，例如 [P12]、[K3]。证据不足时直接说不知道或无法确定，不要编造。

照片：
{photos}

知识：
{knowledge}

问题：{question}
"""

Generate = Callable[[str, list[str]], Optional[str]]


def image_data_url(path: str | Path, max_side: int = MAX_IMAGE_SIDE) -> str:
    with Image.open(path) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _photo_line(photo: dict[str, Any], has_image: bool) -> str:
    mark = "" if has_image else "（无图像）"
    return (
        f"[P{photo['photo_id']}]{mark} {photo.get('time') or '时间未知'} | "
        f"{photo.get('location') or '地点未知'} | {photo.get('text') or ''}"
    )


def build_prompt(question: str, photos: list[dict], knowledge: list[dict], image_flags: list[bool]) -> str:
    photo_lines = "\n".join(_photo_line(p, f) for p, f in zip(photos, image_flags)) or "（无）"
    knowledge_lines = "\n".join(f"[K{i}] {k['title']}：{k['summary']}" for i, k in enumerate(knowledge, start=1)) or "（无）"
    return (
        ANSWER_PROMPT.replace("{photos}", photo_lines)
        .replace("{knowledge}", knowledge_lines)
        .replace("{question}", question.strip())
    )


def parse_citations(answer: str, photos: list[dict], knowledge: list[dict]) -> tuple[list[int], list[str]]:
    photo_ids = {p["photo_id"] for p in photos}
    cited_photos = [pid for pid in dict.fromkeys(int(m) for m in _PHOTO_REF.findall(answer)) if pid in photo_ids]
    cited_knowledge = [
        knowledge[i - 1]["id"] for i in dict.fromkeys(int(m) for m in _KNOWLEDGE_REF.findall(answer)) if 1 <= i <= len(knowledge)
    ]
    return cited_photos, cited_knowledge


def default_generate(prompt: str, images: list[str]) -> Optional[str]:
    return invoke_text_with_backoff(QwenEngine(model_name=ask_model()), prompt, image=images or None)


def answer_question(question: str, evidence: dict[str, Any], *, generate: Optional[Generate] = None) -> dict[str, Any]:
    photos, knowledge = evidence["photos"], evidence["knowledge"]
    flags = [bool(p.get("image_path")) and Path(p["image_path"]).is_file() for p in photos]
    images = [image_data_url(p["image_path"]) for p, has_image in zip(photos, flags) if has_image]
    reply = (generate or default_generate)(build_prompt(question, photos, knowledge, flags), images)
    if reply is None:
        raise RuntimeError("answer model call failed")
    cited_photos, cited_knowledge = parse_citations(reply, photos, knowledge)
    return {"answer": reply.strip(), "cited_photo_ids": cited_photos, "cited_knowledge_ids": cited_knowledge}
