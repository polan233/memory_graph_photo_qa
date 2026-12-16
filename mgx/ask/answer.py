"""Shared answer step over each method's complete retrieved photo evidence and knowledge."""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Optional

from mgx.concurrency import max_workers, thread_map
from mgx.llm import QwenEngine, invoke_text_with_backoff

_CITE_GROUP = re.compile(r"\[\s*((?:[PK]\d+\s*[,，、]\s*)*[PK]\d+)\s*\]")
_CITE_ITEM = re.compile(r"([PK])(\d+)")
_PERSON_CHUNK = re.compile(
    r"人物#(\d+)\s*至\s*#(\d+)|人物#(\d+)((?:、#\d+)+)|人物#(\d+)"
)
_PERSON_HASH = re.compile(r"#(\d+)")
_OCR_QUESTION = re.compile(r"截图|文字|数字|几次|多少次|次数|多少|怎么看出|来源|依据|累计|频率|记录|数据|票|片名")
_PHOTO_RANGE = re.compile(r"\[\s*P(\d+)\s*\]\s*(?:-|–|—|~|～|至)\s*\[\s*P(\d+)\s*\]")
_COMPACT_PHOTO_RANGE = re.compile(r"\[\s*P(\d+)\s*(?:-|–|—|~|～|至)\s*P?(\d+)\s*\]")
_ONE_PERSON = "一位常一起出现的人"
_SEVERAL_PEOPLE = "几位常一起出现的人"
_DOMAIN_LABELS = {
    "time_range": "EXIF日期匹配",
    "location": "地点匹配",
    "people": "人物匹配",
    "text": "OCR文字匹配",
    "event": "活动语义匹配",
    "objects": "物体匹配",
    "environment": "环境匹配",
    "fuzzy_time": "模糊时段匹配",
    "main": "主查询语义匹配",
}

ANSWER_PROMPT = """你是用户的个人照片记忆助手。下面是检索到的照片文字和知识，其中可能有和问题无关的内容。每张照片一行，依次是编号、时间、地点、描述和命中域，没有附带图像。

检索分组只说明照片的召回原因。语义匹配不代表照片一定相关；回答前必须核对时间、地点和描述，不能仅因照片属于某个分组就认定它满足条件。

先用一段话说结论：直接回答问题本身（有没有、几次、是什么），不超过两句。
然后写「具体证据：」，用扁平的一级条目列出与问题相关的记忆，一条一件事、一行说完（时间、地点、内容、引用）。不要嵌套子列表，不要小节标题，不要多级缩进。同一件事发生在不同时间的照片也要考虑进去。
- 每个具体说法后标依据：[P照片编号] 或 [K知识编号]。每个编号单独一个方括号，例如 [P12][P15]，不要写成 [P12, P15]。优先引用照片；只有当某条知识提供了照片给不出的归纳（如总量、习惯、变化趋势）时才引用知识。
- 不要写「人物#数字」这类编号。提到人时用「一位常一起出现的朋友」「几位同伴」这类说法；照片描述里有的外貌或关系可以用。问「和谁」时不要求识别姓名，可以总结多张直接照片中清楚可见的同伴类型和关系，但不能把路人当同伴。
- 严格限定在所问范围：与问题不直接相关的内容不写、不引用（例如问的是用户自己的事物时，不写他人的或宠物的）。知识也必须能支持问题明确给出的时间、地点范围内的说法。证据不足就明说不确定，不编造，不用无关内容凑数。
- 知识是本系统的检索证据，不是外部信息。来源追问可以直接引用知识中明确写出的数字或结论，并说明相关照片分别能佐证什么；不要仅因照片描述没有重复该数字就否定知识。
- 只拍食物或没有人入镜不等于独自用餐，不能据此推断独自用餐或其频率。问「和谁」时只使用有明确同伴互动的人物照片作证据，只拍食物、环境或无人入镜的照片不要列入具体证据，也不要用于结论。检索证据中的照片数量不是总体频率统计，不能据此声称某类活动频率最高；次数问题只能说明证据支持的下限或范围。
- 不要把不同照片里外貌相似的人认定为同一人，除非证据明确给出同一身份；不要仅凭合影推断恋爱、亲属等关系。画面里有人做某项活动不等于用户本人参与，问用户会做什么、偏好什么时，不能把明确是他人的活动列成用户的活动或偏好。
- 照片描述是机器生成的，可能生硬或有误，转述成自然的话再说；拿不准的细节用「可能」「疑似」。
- 篇幅随问题需要：简单的是非或单一事实问题仍然简短；需要列举时用简短条目。同一路程或同一事件合并为一条，无关内容和排除项不写。简单问题最多 500 字；复杂聚合、对比或盘点问题最多 1000 字，特别复杂时可略长以保证完整，不要寒暄和收尾总结。

检索分组：
{photo_groups}

照片详情（每张仅一次）：
{photos}

知识：
{knowledge}

问题：{question}
"""

MERGE_PROMPT = """你是用户的个人照片记忆助手。下面是同一问题的分批检索结果，每批来自不同照片。请合并去重并直接回答原问题，保留各批中不同时间、地点和事件的相关证据，不能只保留第一批，也不能新增分批结果没有的事实。

先用一段话说直接结论，然后写「具体证据：」，用扁平的一级条目列出相关记忆，一条一件事、一行说完。合并同一事件，避免逐张复述和堆砌不确定项。每个具体说法后保留对应的 [P照片编号]；知识只有提供照片给不出的归纳时才引用 [K知识编号]，来源追问可直接引用知识明确写出的数字，不能把系统知识称作外部信息。问「和谁」时不要求姓名，可总结直接照片中清楚可见的同伴类型，但不能把路人当同伴；只使用有明确同伴互动的人物照片，只拍食物、环境或无人入镜的照片不要列为证据，也不等于独自用餐。不要把不同照片里相似的人认定为同一人，不要仅凭合影推断恋爱或亲属关系。他人出现在某项活动中不等于用户本人参与。检索证据数量不是总体频率统计，不能据此声称频率最高。严格限定问题明确给出的时间、地点范围，证据不足就明说不确定。不要写「人物#数字」，无关内容和排除项不写，简单问题最多 500 字；复杂聚合、对比或盘点问题最多 1000 字，特别复杂时可略长以保证完整。

分批检索结果：
{partials}

知识：
{knowledge}

问题：{question}
"""


def ask_answer_model() -> str:
    return os.getenv("MGX_ASK_ANSWER_MODEL", "qwen3.8-flash")


def _photo_line(photo: dict[str, Any], include_ocr: bool = False) -> str:
    labels = [label for domain, label in _DOMAIN_LABELS.items() if domain in photo.get("matched_domains", {})]
    if photo.get("expanded"):
        labels.append("图谱扩展")
    suffix = " | 命中域：" + "、".join(labels) if labels else ""
    if include_ocr and photo.get("ocr"):
        ocr = " / ".join(str(photo["ocr"]).splitlines())[:500]
        suffix += f" | OCR：{ocr}"
    return (
        f"[P{photo['photo_id']}] {photo.get('time') or '时间未知'} | "
        f"{photo.get('location') or '地点未知'} | {photo.get('text') or ''}{suffix}"
    )


def _photo_groups(photos: list[dict]) -> str:
    lines = []
    for domain, label in _DOMAIN_LABELS.items():
        ids = [photo["photo_id"] for photo in photos if domain in photo.get("matched_domains", {})]
        if ids:
            lines.append(f"- {label}：" + "、".join(f"P{pid}" for pid in ids))
    expanded = [photo["photo_id"] for photo in photos if photo.get("expanded")]
    if expanded:
        lines.append("- 图谱扩展：" + "、".join(f"P{pid}" for pid in expanded))
    return "\n".join(lines) or "（无）"


def _knowledge_lines(knowledge: list[dict]) -> str:
    return "\n".join(f"[K{i}] {k['title']}：{k['summary']}" for i, k in enumerate(knowledge, start=1)) or "（无）"


def build_prompt(question: str, photos: list[dict], knowledge: list[dict]) -> str:
    include_ocr = bool(_OCR_QUESTION.search(question)) or any(
        "text" in photo.get("matched_domains", {}) for photo in photos
    )
    photo_lines = "\n".join(_photo_line(p, include_ocr) for p in photos) or "（无）"
    return (
        ANSWER_PROMPT.replace("{photo_groups}", _photo_groups(photos))
        .replace("{photos}", photo_lines)
        .replace("{knowledge}", _knowledge_lines(knowledge))
        .replace("{question}", question.strip())
    )


def _batch_prompt(question: str, photos: list[dict], index: int, total: int) -> str:
    return (
        f"这是同一问题的第 {index}/{total} 批照片。只整理本批与问题相关的证据，保留照片引用；后续会统一汇总。\n\n"
        + build_prompt(question, photos, [])
    )


def _merge_prompt(question: str, partials: list[str], knowledge: list[dict]) -> str:
    partial_text = "\n\n".join(f"批次 {i}：\n{text}" for i, text in enumerate(partials, start=1))
    return (
        MERGE_PROMPT.replace("{partials}", partial_text)
        .replace("{knowledge}", _knowledge_lines(knowledge))
        .replace("{question}", question.strip())
    )


def _person_count(match: re.Match) -> int:
    if match.group(1) is not None:
        start_n, end_n = int(match.group(1)), int(match.group(2))
        return end_n - start_n + 1 if end_n >= start_n else 2
    if match.group(3) is not None:
        return 1 + len(_PERSON_HASH.findall(match.group(4)))
    return 1


def hide_person_labels(text: str) -> str:
    """Replace face-cluster numbers. One id becomes one person; a list becomes several."""
    def repl(match: re.Match) -> str:
        return _ONE_PERSON if _person_count(match) == 1 else _SEVERAL_PEOPLE
    return _PERSON_CHUNK.sub(repl, text or "")


def _expand_photo_ranges(text: str, photo_ids: set[int]) -> str:
    def repl(match: re.Match) -> str:
        start, end = int(match.group(1)), int(match.group(2))
        if start > end or start not in photo_ids or end not in photo_ids:
            return match.group(0)
        return "".join(f"[P{pid}]" for pid in sorted(photo_ids) if start <= pid <= end)

    return _COMPACT_PHOTO_RANGE.sub(repl, _PHOTO_RANGE.sub(repl, text or ""))


def parse_citations(answer: str, photos: list[dict], knowledge: list[dict]) -> tuple[list[int], list[str]]:
    """Photo and knowledge ids in first-seen order. One bracket may list several ids."""
    photo_ids = {p["photo_id"] for p in photos}
    answer = _expand_photo_ranges(answer, photo_ids)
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
Generate = Callable[[str, list[str]], Optional[str]]


def default_generate(prompt: str, images: list[str]) -> Optional[str]:
    return invoke_text_with_backoff(
        QwenEngine(model_name=ask_answer_model(), enable_thinking=False), prompt, image=images or None,
        temperature=ANSWER_TEMPERATURE,
    )


def answer_question(
    question: str,
    evidence: dict[str, Any],
    *,
    generate: Optional[Generate] = None,
    batch_size: int = 96,
) -> dict[str, Any]:
    photos, knowledge = evidence["photos"], evidence["knowledge"]
    batch_size = int(batch_size)
    batch_concurrency = max_workers("MGX_ASK_ANSWER_BATCH_CONCURRENCY", default=2)
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    batches = [photos[i:i + batch_size] for i in range(0, len(photos), batch_size)] or [[]]
    prompt_batches = [[photo["photo_id"] for photo in batch] for batch in batches]
    call = generate or default_generate
    batch_prompts: list[str] = []
    batch_raw_replies: list[str] = []

    if len(batches) == 1:
        prompt = build_prompt(question, photos, knowledge)
        batch_prompts.append(prompt)
        raw_reply = call(prompt, [])
        if raw_reply is None:
            raise RuntimeError("answer model call failed")
    else:
        batch_prompts = [
            _batch_prompt(question, batch, index, len(batches))
            for index, batch in enumerate(batches, start=1)
        ]

        def run_batch(item: tuple[int, str]) -> tuple[int, str]:
            index, batch_prompt = item
            reply = call(batch_prompt, [])
            if reply is None:
                raise RuntimeError(f"answer model call failed for batch {index}")
            return index, reply

        replies = thread_map(run_batch, enumerate(batch_prompts, start=1), workers=batch_concurrency)
        for _, reply in replies:
            batch_raw_replies.append(reply)
        prompt = _merge_prompt(question, batch_raw_replies, knowledge)
        raw_reply = call(prompt, [])
        if raw_reply is None:
            raise RuntimeError("answer model merge call failed")

    shown = hide_person_labels(_expand_photo_ranges(raw_reply.strip(), {p["photo_id"] for p in photos}))
    cited_photos, cited_knowledge = parse_citations(shown, photos, knowledge)
    return {
        "answer": shown,
        "cited_photo_ids": cited_photos,
        "cited_knowledge_ids": cited_knowledge,
        "prompt": prompt,
        "raw_reply": raw_reply,
        "model": ask_answer_model(),
        "candidate_photo_count": len(photos),
        "prompt_batch_count": len(batches),
        "prompt_batches": prompt_batches,
        "batch_prompts": batch_prompts,
        "batch_raw_replies": batch_raw_replies,
        "answer_batch_concurrency": batch_concurrency,
    }
