"""Shared answer step: one text call over a method's retrieved photo text and knowledge."""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Optional

from mgx.llm import QwenEngine, invoke_text_with_backoff

_CITE_GROUP = re.compile(r"\[\s*((?:[PK]\d+\s*[,，、]\s*)*[PK]\d+)\s*\]")
_CITE_ITEM = re.compile(r"([PK])(\d+)")

ANSWER_PROMPT = """你是用户的个人照片记忆助手。下面是检索到的照片文字和知识，其中可能有和问题无关的内容。每张照片一行，依次是编号、时间、地点、描述，没有附带图像。

先用一句话直接回答。
再把检索结果中与问题相关的记忆尽量说全。问「几次」「哪些」「都有谁」时，逐一列出每一次或每一项，带上时间、地点和照片引用；同一件事发生在不同时间的照片也要考虑进去。
- 每个具体说法后标依据：[P照片编号] 或 [K知识编号]。每个编号单独一个方括号，例如 [P12][P15]，不要写成 [P12, P15]。能用照片佐证的尽量引用照片。
- 与问题无关的照片和知识不写、不引用。证据不足就明说不确定，不编造，不用无关内容凑数。
- 篇幅随问题需要：简单的是非或单一事实问题仍然简短；需要列举时可以用简短的条目列表。全文一般不超过 500 字，不要寒暄和收尾总结。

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
    """Photo and knowledge ids in first-seen order. One bracket may list several ids."""
    photo_ids = {p["photo_id"] for p in photos}
    cited_photos: list[int] = []
    cited_knowledge: list[str] = []
    seen_photos: set[int] = set()
    seen_knowledge: set[int] = set()
    for group in _CITE_GROUP.finditer(answer or ""):
        for kind, number in _CITE_ITEM.findall(group.group(1)):
            n = int(number)
            if kind == "P":
                if n not in photo_ids or n in seen_photos:
                    continue
                seen_photos.add(n)
                cited_photos.append(n)
                continue
            if n in seen_knowledge or not 1 <= n <= len(knowledge):
                continue
            seen_knowledge.add(n)
            cited_knowledge.append(knowledge[n - 1]["id"])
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
