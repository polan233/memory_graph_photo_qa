"""Shared answer step: one text call over a method's retrieved photo text and knowledge."""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Optional

from mgx.llm import QwenEngine, invoke_text_with_backoff

_PHOTO_REF = re.compile(r"\[P(\d+)\]")
_KNOWLEDGE_REF = re.compile(r"\[K(\d+)\]")

ANSWER_PROMPT = """你是用户的个人照片记忆助手。下面是检索到的照片文字和知识，其中可能有和问题无关的内容。每张照片一行，依次是编号、时间、地点、描述，没有附带图像。

只回答问题本身，到能回答为止。
- 与问题无关的照片和知识不要写入回答，也不要引用。
- 不要补充问题没问的时间、地点、人物、经过或感想。
- 相关材料只保留答案所必需的，不要逐条复述。
- 依据标在对应结论后：[P照片编号]、[K知识编号]，例如 [P12]、[K3]。
- 证据不足时用一句话说不知道或无法确定，不要编造，也不要用无关内容凑答案。
- 写法固定，篇幅由问题决定，不由材料多少决定：先一句直接回答；还需要具体事实时，再用不超过三句。是非或单一事实只用一两句。全文不超过 150 字。用连贯短段，不要标题、条目列表、寒暄或收尾总结。

照片：
{photos}

知识：
{knowledge}

问题：{question}
"""

Generate = Callable[[str, list[str]], Optional[str]]


def ask_answer_model() -> str:
    return os.getenv("MGX_ASK_ANSWER_MODEL", "qwen3.8-flash")


def _photo_line(photo: dict[str, Any]) -> str:
    return (
        f"[P{photo['photo_id']}] {photo.get('time') or '时间未知'} | "
        f"{photo.get('location') or '地点未知'} | {photo.get('text') or ''}"
    )


def build_prompt(question: str, photos: list[dict], knowledge: list[dict]) -> str:
    photo_lines = "\n".join(_photo_line(p) for p in photos) or "（无）"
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
    return invoke_text_with_backoff(
        QwenEngine(model_name=ask_answer_model(), enable_thinking=False), prompt, image=images or None
    )


def answer_question(question: str, evidence: dict[str, Any], *, generate: Optional[Generate] = None) -> dict[str, Any]:
    photos, knowledge = evidence["photos"], evidence["knowledge"]
    prompt = build_prompt(question, photos, knowledge)
    reply = (generate or default_generate)(prompt, [])
    if reply is None:
        raise RuntimeError("answer model call failed")
    cited_photos, cited_knowledge = parse_citations(reply, photos, knowledge)
    return {
        "answer": reply.strip(),
        "cited_photo_ids": cited_photos,
        "cited_knowledge_ids": cited_knowledge,
        "prompt": prompt,
        "raw_reply": reply,
        "model": ask_answer_model(),
    }
