"""Shared answer step: one text call over a method's retrieved photo text and knowledge."""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Optional

from mgx.llm import QwenEngine, invoke_text_with_backoff

_CITE_GROUP = re.compile(r"\[\s*((?:[PK]\d+\s*[,，、]\s*)*[PK]\d+)\s*\]")
_CITE_ITEM = re.compile(r"([PK])(\d+)")
# Same shapes as mgx.study.knowledge_text: 人物#N, 人物#N、#M, and 人物#N 至 #M.
_PERSON_CHUNK = re.compile(
    r"人物#(\d+)\s*至\s*#(\d+)|人物#(\d+)((?:、#\d+)+)|人物#(\d+)"
)
_PERSON_HASH = re.compile(r"#(\d+)")
_ONE_PERSON = "一位常一起出现的人"
_SEVERAL_PEOPLE = "几位常一起出现的人"

ANSWER_PROMPT = """你是用户的个人照片记忆助手。下面是检索到的照片文字和知识，其中可能有和问题无关的内容。每张照片一行，依次是编号、时间、地点、描述，没有附带图像。

先用一段话说结论：直接回答问题本身（有没有、几次、是什么），不超过两句。
然后写「具体证据：」，用扁平的一级条目列出与问题相关的记忆，一条一件事、一行说完（时间、地点、内容、引用）。不要嵌套子列表，不要小节标题，不要多级缩进。同一件事发生在不同时间的照片也要考虑进去。
- 每个具体说法后标依据：[P照片编号] 或 [K知识编号]。每个编号单独一个方括号，例如 [P12][P15]，不要写成 [P12, P15]。优先引用照片；只有当某条知识提供了照片给不出的归纳（如总量、习惯、变化趋势）时才引用知识。
- 不要写「人物#数字」这类编号。提到人时用「一位常一起出现的朋友」「几位同伴」这类说法；照片描述里有的外貌或关系可以用。
- 严格限定在所问范围：与问题不直接相关的内容不写、不引用（例如问的是用户自己的事物时，不写他人的或宠物的）。证据不足就明说不确定，不编造，不用无关内容凑数。
- 照片描述是机器生成的，可能生硬或有误，转述成自然的话再说；拿不准的细节用「可能」「疑似」。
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


def _person_count(match: re.Match) -> int:
    if match.group(1) is not None:
        start_n, end_n = int(match.group(1)), int(match.group(2))
        return end_n - start_n + 1 if start_n <= end_n else 2
    if match.group(3) is not None:
        return 1 + len(_PERSON_HASH.findall(match.group(4)))
    return 1


def hide_person_labels(text: str) -> str:
    """Replace face-cluster numbers. One id becomes one person; a list becomes several."""
    def repl(match: re.Match) -> str:
        return _ONE_PERSON if _person_count(match) == 1 else _SEVERAL_PEOPLE
    return _PERSON_CHUNK.sub(repl, text or "")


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


ANSWER_TEMPERATURE = float(os.getenv("MGX_ASK_ANSWER_TEMPERATURE", "0.3"))


def default_generate(prompt: str, images: list[str]) -> Optional[str]:
    return invoke_text_with_backoff(
        QwenEngine(model_name=ask_answer_model(), enable_thinking=False), prompt, image=images or None,
        temperature=ANSWER_TEMPERATURE,
    )


def answer_question(question: str, evidence: dict[str, Any], *, generate: Optional[Generate] = None) -> dict[str, Any]:
    photos, knowledge = evidence["photos"], evidence["knowledge"]
    prompt = build_prompt(question, photos, knowledge)
    reply = (generate or default_generate)(prompt, [])
    if reply is None:
        raise RuntimeError("answer model call failed")
    shown = hide_person_labels(reply.strip())
    cited_photos, cited_knowledge = parse_citations(shown, photos, knowledge)
    return {
        "answer": shown,
        "cited_photo_ids": cited_photos,
        "cited_knowledge_ids": cited_knowledge,
        "prompt": prompt,
        "raw_reply": reply,
        "model": ask_answer_model(),
    }
