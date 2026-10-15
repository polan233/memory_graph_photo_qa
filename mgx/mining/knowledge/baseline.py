"""Baseline knowledge mining: sliding window LLM extraction without graph edges."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from mgx.concurrency import thread_map
from mgx.graph.common import embed_texts
from mgx.llm import invoke_engine_json
from mgx.llm import QwenEngine, topic_text_model
from mgx.mining.tagging import TAG_KINDS

_WINDOW_SIZE = 10
_OVERLAP = 2
_MERGE_WINDOWS = 3
_MAX_RETRIES = 3
_RETRY_DELAYS = [1, 2, 4]

_SINGLE_WINDOW_PROMPT = """System instruction:
You are an intelligent agent capable of generating a list of FACTS or KNOWLEDGE
that can be inferred from the given memories. Focus on relatively important
high-level semantic knowledge and focus less on trivial events. Avoid specific
details about individual media. The knowledge should be detailed and self-contained.

Exemplar semantic knowledge includes:

## stable — 用户长期稳定的偏好、习惯、身份特征
Examples:
- "用户偏好安静的自然环境，多次选择在非节假日出行"
- "用户对建筑设计有持续兴趣，尤其关注古典园林"

## contextual — 与特定情境/时期相关的规律
Examples:
- "2023-2024年期间，用户频繁出入上海浦东地区，与工作变动相关"
- "夏季照片中多次出现海边场景，用户有明显的夏季海滨偏好"

## evolving — 随时间推移可观察到的变化趋势
Examples:
- "从2022到2024年，用户的社交圈从大学同学逐渐转向同事群体"
- "用户饮食偏好从重口味逐渐转向清淡，2024年起照片中频繁出现素食"

Also identify the most representative episodic memories (photo_ids) that contribute
to each knowledge.

Output JSON: {"knowledge": [{"knowledge_title": "...", "knowledge": "...", "photo_ids": [...]}]}

Input:
<Structured captured memories in the sliding window>
"""

_MERGE_PROMPT = """System instruction:
You are merging knowledge items derived from 3 overlapping time windows.
Some items describe the same phenomenon from different perspectives — merge them.
Others are genuinely distinct — keep them separate.

## Rules
- If multiple items describe the same phenomenon → output 1 merged item with at most 3 of the most representative photo_ids, not the union of every id
- If distinct → keep all
- merged knowledge_title and knowledge should be self-contained and more precise than the originals
- Prefer concrete numbers and time ranges over vague terms
- photo_ids must ONLY reuse integer photo_ids from the input items above; never invent new ids like "w1_k1_001"

## Window knowledge
{window_1_knowledge}
{window_2_knowledge}
{window_3_knowledge}

Output JSON: {{"merged_knowledge": [{{"knowledge_title": "...", "knowledge": "...", "photo_ids": [...]}}]}}
Only output JSON, no markdown.
"""


def _compute_embedding(text: str) -> str | None:
    if not text:
        return None
    try:
        vectors = embed_texts([text])
        if vectors and vectors[0]:
            return json.dumps(vectors[0])
    except Exception:
        pass
    return None


MAX_EVIDENCE_PHOTOS = 3


def _sanitize_photo_ids(photo_ids: list[Any]) -> list[int]:
    """整数 photo_id，去掉编造的 window key，只留前 3 个代表性照片。"""
    result: list[int] = []
    for p in photo_ids or []:
        try:
            result.append(int(p))
        except (ValueError, TypeError):
            continue
    return result[:MAX_EVIDENCE_PHOTOS]


def _insert_baseline_knowledge(graph_conn, k_id: str, title: str, summary: str,
                                knowledge_data: dict, confidence: float,
                                run_id: str, source: str = "window") -> None:
    knowledge_data = dict(knowledge_data)
    knowledge_data["photo_ids"] = _sanitize_photo_ids(knowledge_data.get("photo_ids"))
    knowledge_data["source"] = source
    now = datetime.now(timezone.utc).isoformat()
    title_emb = _compute_embedding(title)
    summary_emb = _compute_embedding(summary)
    graph_conn.execute(
        """INSERT INTO akb_knowledge
           (id, knowledge_type, title, summary, knowledge_json, confidence,
            source_run_id, title_embedding_json, summary_embedding_json, created_at)
           VALUES (?, 'baseline', ?, ?, ?, ?, ?, ?, ?, ?)""",
        (k_id, title, summary,
         json.dumps(knowledge_data, ensure_ascii=False), confidence,
         run_id, title_emb, summary_emb, now),
    )


def _photo_id_to_text(graph_conn, photo_id: int) -> str:
    """Extract structured text for a single photo from graph nodes + context_text_units."""
    node = graph_conn.execute(
        "SELECT payload_json FROM nodes WHERE photo_id=? AND type='memory'",
        (photo_id,),
    ).fetchone()
    payload = {}
    if node:
        payload = json.loads(node[0]) if isinstance(node[0], str) else (node[0] or {})

    lines = [f"photo_id={photo_id}"]
    time_data = payload.get("time", {})
    if time_data:
        lines.append(f"time: {json.dumps(time_data, ensure_ascii=False)}")
    loc = payload.get("location", {})
    if loc:
        lines.append(f"location: {json.dumps(loc, ensure_ascii=False)}")
    if payload.get("ai_event"):
        lines.append(f"caption: {payload['ai_event']}")
    if payload.get("environment"):
        lines.append(f"environment: {payload['environment']}")
    objects = payload.get("objects") or []
    if objects:
        lines.append(f"objects: {', '.join(map(str, objects))}")
    if payload.get("all_text"):
        lines.append(f"ocr: {payload['all_text']}")

    tags: dict[str, list[str]] = {kind: [] for kind in TAG_KINDS}
    for kind, text in graph_conn.execute(
        "SELECT alias_kind, text FROM context_text_units WHERE photo_id=? AND unit_type='alias' ORDER BY id",
        (photo_id,),
    ).fetchall():
        tags.setdefault(kind, []).append(text)
    for kind in TAG_KINDS:
        if tags[kind]:
            lines.append(f"{kind}_tags: {', '.join(tags[kind])}")

    return "\n".join(lines)


def _window_text(window_photos: list[int], graph_conn) -> str:
    return "\n\n---\n\n".join(_photo_id_to_text(graph_conn, pid) for pid in window_photos)


def _extract_window_knowledge(window_text: str) -> list[dict]:
    """Call LLM to extract knowledge from a single window."""
    prompt = _SINGLE_WINDOW_PROMPT + f"\n\n{window_text}"

    engine = QwenEngine(model_name=topic_text_model())
    last_error = None
    for attempt in range(_MAX_RETRIES):
        try:
            result = invoke_engine_json(engine, prompt, max_retries=1, output_language="zh")
            data = result.get("json") or {}
            knowledge_list = data.get("knowledge") or []
            if not isinstance(knowledge_list, list):
                raise ValueError("knowledge must be a list")
            return knowledge_list
        except Exception as e:
            last_error = e
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_DELAYS[attempt])
    raise RuntimeError(f"Failed after {_MAX_RETRIES} retries: {last_error}")


def _window_knowledge_or_none(window_text: str) -> list[dict] | None:
    try:
        return _extract_window_knowledge(window_text)
    except Exception:
        return None


def _merge_group(group: list[list[dict]]) -> list[dict]:
    if len(group) == 1:
        return group[0]

    window_texts = []
    for j, kg in enumerate(group):
        window_texts.append(
            f"Window {j+1}:\n" +
            "\n".join(
                f"- [{k.get('knowledge_title','')}] {k.get('knowledge','')} (photo_ids: {k.get('photo_ids', [])})"
                for k in kg
            )
        )

    prompt = _MERGE_PROMPT.format(
        window_1_knowledge=window_texts[0],
        window_2_knowledge=window_texts[1] if len(window_texts) > 1 else "N/A",
        window_3_knowledge=window_texts[2] if len(window_texts) > 2 else "N/A",
    )

    engine = QwenEngine(model_name=topic_text_model())
    for attempt in range(_MAX_RETRIES):
        try:
            result = invoke_engine_json(engine, prompt, max_retries=1, output_language="zh")
            data = result.get("json") or {}
            merged_items = data.get("merged_knowledge") or []
            if not isinstance(merged_items, list):
                raise ValueError("merged_knowledge must be a list")
            return merged_items
        except Exception:
            if attempt < _MAX_RETRIES - 1:
                time.sleep(_RETRY_DELAYS[attempt])
    # 合并失败 — fallback 直接保留原始 knowledge
    return [item for kg in group for item in kg]


def _merge_window_knowledge(knowledge_groups: list[list[dict]]) -> list[dict]:
    """Merge knowledge from 3 consecutive windows; groups are independent and merged concurrently."""
    if not knowledge_groups:
        return []
    if len(knowledge_groups) == 1:
        return knowledge_groups[0]
    groups = [knowledge_groups[i:i + _MERGE_WINDOWS] for i in range(0, len(knowledge_groups), _MERGE_WINDOWS)]
    return [item for merged in thread_map(_merge_group, groups) for item in merged]


def run_baseline_knowledge_mining(
    graph_conn,
    *,
    run_id: str,
) -> dict[str, Any]:
    """Run baseline sliding-window knowledge mining.

    All photos sorted by EXIF time → sliding window (size=10, overlap=2)
    → LLM extraction per window → cross-window merge (3 windows) → store.
    """
    # 1. 获取所有照片并按时间排序
    nodes = graph_conn.execute(
        "SELECT photo_id, payload_json FROM nodes WHERE type='memory' AND photo_id IS NOT NULL"
    ).fetchall()

    photo_times: list[tuple[int, str]] = []
    for n in nodes:
        pid = n[0]
        payload = json.loads(n[1]) if isinstance(n[1], str) else (n[1] or {})
        time_data = payload.get("time", {})
        ts = time_data.get("absolute") or time_data.get("iso") or time_data.get("original") or ""
        if not ts and time_data.get("year"):
            ts = f"{time_data['year']}-{time_data.get('month',1):02d}-{time_data.get('day',1):02d}"
        photo_times.append((pid, str(ts)))

    photo_times.sort(key=lambda x: x[1])
    sorted_photo_ids = [pt[0] for pt in photo_times]

    # 2. 滑动窗口
    total = len(sorted_photo_ids)
    windows: list[list[int]] = []
    step = _WINDOW_SIZE - _OVERLAP
    for start in range(0, total, step):
        window = sorted_photo_ids[start:start + _WINDOW_SIZE]
        if len(window) >= 3:  # 至少 3 张才值得归纳
            windows.append(window)
        if start + _WINDOW_SIZE >= total:
            break

    # 3. 每窗口 LLM 提取（并发调用；读库与写库都在当前线程）
    window_texts = [_window_text(window, graph_conn) for window in windows]
    all_window_knowledge: list[list[dict]] = []
    for i, kg in enumerate(thread_map(_window_knowledge_or_none, window_texts)):
        if kg is None:
            continue
        try:
            all_window_knowledge.append(kg)
            # 存储单窗口 knowledge
            for item in kg:
                k_id = f"bl_win_{uuid.uuid4().hex[:8]}"
                confidence = float(item.get("confidence") or 0.7)
                _insert_baseline_knowledge(
                    graph_conn, k_id,
                    item.get("knowledge_title", ""),
                    item.get("knowledge", ""),
                    {"photo_ids": item.get("photo_ids", []),
                     "window_index": i},
                    confidence, run_id, source="window",
                )
        except Exception:
            # 单个窗口失败不影响其他窗口
            continue

    # 4. 跨窗口合并
    merged_knowledge = _merge_window_knowledge(all_window_knowledge)
    merged_count = 0
    for item in merged_knowledge:
        title = item.get("knowledge_title", "")
        summary = item.get("knowledge", "")
        if not title or not summary:
            continue
        k_id = f"bl_mrg_{uuid.uuid4().hex[:8]}"
        confidence = float(item.get("confidence") or 0.7)
        _insert_baseline_knowledge(
            graph_conn, k_id, title, summary,
            {"photo_ids": item.get("photo_ids", [])},
            confidence, run_id, source="merged_3w",
        )
        merged_count += 1

    graph_conn.commit()
    return {
        "total_photos": total,
        "windows": len(windows),
        "window_knowledge_generated": sum(len(k) for k in all_window_knowledge),
        "merged_knowledge_generated": merged_count,
    }
