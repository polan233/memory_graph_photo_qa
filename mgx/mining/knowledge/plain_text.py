"""Participant-facing pattern title/summary: detect internal wording and rewrite it."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

INTERNAL_PHRASES = ("标签", "种子", "维度")

INTERNAL_TERMS = (
    "ai_event",
    "ai_location",
    "location_alias",
    "location_ai_type",
    "location_city",
    "location_province",
    "location_district",
    "fuzzy_time",
    "fuzzy_location",
    "time_year",
    "time_season",
    "time_month",
    "time_weekday",
    "time_of_day",
    "activity_cluster",
    "time_alias",
    "change_dim",
    "condition_dim",
    "action_dim",
    "key_shift",
    "observed_ratio",
    "cluster_id",
    "person",
    "alias",
    "cross_analyze",
    "compare_segments",
    "scan_time_patterns",
    "scan_location_patterns",
    "scan_people_patterns",
    "scan_activity_clusters",
    "scan_event_patterns",
    "output_stable_pattern",
    "output_contextual_pattern",
    "output_evolving_pattern",
    "segment_profile",
    "list_time_segments",
    "suggest_exploration_plan",
    "suggest_stable_exploration_plan",
    "get_raw_findings",
    "source_seeds",
    "seed_label",
    "seed_kind",
    "knowledge_json",
    "knowledge_type",
    "divergence_hint",
    "raw_finding",
    "raw_findings",
    "title_embedding",
    "summary_embedding",
    "seed",
)

PARTICIPANT_TEXT_RULE = """
## 参与者会读到的 title 和 summary

title 和 summary 会原样展示给实验参与者，只用日常生活里的说法。
不要出现字段名、工具名、维度名，例如 ai_event、location_alias、fuzzy_time、person、cross_analyze、compare_segments、alias，也不要出现「标签」「种子」「seed」「维度」。
工具返回里如果有这些词，写进 title 和 summary 时改成具体的场所、活动或时间。
数字、半角百分号和「人物#N」编号保持原样，不要改结论。
evidence 不给参与者看，可以写工具名和维度名。
""".strip()

_TERMS = frozenset(INTERNAL_TERMS)
_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_NUMBER = re.compile(r"\d+(?:\.\d+)?%?")
_HASH_ID = re.compile(r"#(\d+)")


def internal_terms(text: str) -> tuple[str, ...]:
    """Internal words in display order. Empty when the text is safe to show."""
    if not text:
        return ()
    found: list[str] = []
    seen: set[str] = set()

    def add(term: str) -> None:
        if term not in seen:
            seen.add(term)
            found.append(term)

    for phrase in INTERNAL_PHRASES:
        if phrase in text:
            add(phrase)
    for match in _IDENT.finditer(text):
        token = match.group(0).lower()
        if token in _TERMS:
            add(token)
            continue
        for part in token.split("_"):
            if part in _TERMS:
                add(part)
            elif part.endswith("s") and part[:-1] in _TERMS:
                add(part[:-1])
    return tuple(found)


def _canon_number(token: str) -> tuple[str, bool]:
    percent = token.endswith("%")
    body = token[:-1] if percent else token
    if "." in body:
        text = format(float(body), "f").rstrip("0").rstrip(".")
    else:
        text = str(int(body))
    return text, percent


def _multiset(items) -> tuple:
    return tuple(sorted(Counter(items).elements()))


def same_figures(before: str, after: str) -> bool:
    """Arabic numbers (percent sign included) and #N ids, compared as multisets."""
    def keys(text: str) -> tuple:
        numbers = _multiset(_canon_number(token) for token in _NUMBER.findall(text or ""))
        ids = _multiset(str(int(token)) for token in _HASH_ID.findall(text or ""))
        return numbers, ids

    return keys(before) == keys(after)


def find_pattern_hits(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    hits = []
    for knowledge_id, title, summary in conn.execute(
        "SELECT id, title, summary FROM akb_knowledge WHERE knowledge_type='pattern' ORDER BY id"
    ):
        terms: list[str] = []
        seen: set[str] = set()
        for term in (*internal_terms(title or ""), *internal_terms(summary or "")):
            if term not in seen:
                seen.add(term)
                terms.append(term)
        if terms:
            hits.append({
                "id": knowledge_id,
                "title": title,
                "summary": summary,
                "terms": tuple(terms),
            })
    return hits


def _rewrite_prompt(title: str, summary: str) -> str:
    banned = "、".join([*INTERNAL_PHRASES, *INTERNAL_TERMS])
    return (
        "把下面这条个人照片记忆的标题和摘要改写成普通人能看懂的话。只改措辞，不改结论。\n"
        "必须保留全部数字：数值、出现次数、半角百分号都要和原文一致，百分号要紧贴数字。\n"
        "必须保留全部「人物#数字」和单独的 #数字 编号，不能更换，也不能删掉。\n"
        f"不要出现这些内部词：{banned}。\n"
        "只输出一个 JSON 对象，键只有 title 和 summary。\n\n"
        f"原标题：{title}\n"
        f"原摘要：{summary}\n"
    )


def _candidate(old_title: str, old_summary: str, parsed: Any) -> tuple[str, str] | None:
    if not isinstance(parsed, dict):
        return None
    title = parsed.get("title")
    summary = parsed.get("summary")
    if not isinstance(title, str) or not isinstance(summary, str):
        return None
    title, summary = title.strip(), summary.strip()
    if not title or not summary:
        return None
    if internal_terms(title) or internal_terms(summary):
        return None
    if not same_figures(old_title, title) or not same_figures(old_summary, summary):
        return None
    return title, summary


def _load_payload(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return {}
    return dict(payload)


def _with_trace(payload: dict[str, Any], row, *, failed: bool) -> dict[str, Any]:
    traced = dict(payload)
    traced["original_title"] = row["title"]
    traced["original_summary"] = row["summary"]
    if failed:
        traced["plain_rewrite_failed"] = True
    else:
        traced.pop("plain_rewrite_failed", None)
    return traced


def _store_embeddings(row, new_title: str, new_summary: str) -> tuple[str | None, str | None]:
    from mgx.graph.common import embed_texts

    title_vec = row["title_embedding_json"]
    summary_vec = row["summary_embedding_json"]
    if new_title != row["title"] and title_vec is not None:
        title_vec = json.dumps(embed_texts([new_title])[0])
    if new_summary != row["summary"] and summary_vec is not None:
        summary_vec = json.dumps(embed_texts([new_summary])[0])
    return title_vec, summary_vec


def _refresh_knowledge_embeddings(conn, knowledge_id: str, title: str, summary: str) -> None:
    from datetime import datetime, timezone

    from mgx.graph.common import embed_texts
    from mgx.graph.context_units import text_hash

    models = [row[0] for row in conn.execute(
        "SELECT model FROM knowledge_embeddings WHERE knowledge_id=?", (knowledge_id,)
    )]
    if not models:
        return
    text = f"{title}\n{summary}".strip()
    vector = json.dumps(embed_texts([text])[0])
    digest = text_hash(text)
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "UPDATE knowledge_embeddings SET text_hash=?, embedding_json=?, updated_at=? "
        "WHERE knowledge_id=? AND model=?",
        [(digest, vector, now, knowledge_id, model) for model in models],
    )


def rewrite_pattern_text(
    graph_db_path: str | Path,
    *,
    engine=None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, int]:
    """Rewrite pattern title/summary that contain internal words. One transaction."""
    from mgx.graph.schema import connect_graph_db
    from mgx.llm import QwenEngine, invoke_json_with_backoff, topic_text_model

    conn = connect_graph_db(graph_db_path)
    try:
        rows = conn.execute(
            "SELECT id, title, summary, knowledge_json, title_embedding_json, summary_embedding_json "
            "FROM akb_knowledge WHERE knowledge_type='pattern'"
        ).fetchall()
        hits = [row for row in rows if internal_terms(row["title"]) or internal_terms(row["summary"])]
        stats = {
            "scanned": len(rows),
            "rewritten": 0,
            "failed": 0,
            "skipped": len(rows) - len(hits),
        }
        if not hits:
            return stats
        if engine is None:
            engine = QwenEngine(topic_text_model())
        for row in hits:
            parsed = invoke_json_with_backoff(
                engine, _rewrite_prompt(row["title"], row["summary"]), sleep=sleep,
            )
            candidate = _candidate(row["title"], row["summary"], parsed)
            payload = _load_payload(row["knowledge_json"])
            if candidate is None:
                conn.execute(
                    "UPDATE akb_knowledge SET knowledge_json=?, updated_at=datetime('now') WHERE id=?",
                    (json.dumps(_with_trace(payload, row, failed=True), ensure_ascii=False), row["id"]),
                )
                stats["failed"] += 1
                logger.info("pattern plain rewrite kept original id=%s", row["id"])
                continue
            new_title, new_summary = candidate
            title_vec, summary_vec = _store_embeddings(row, new_title, new_summary)
            conn.execute(
                "UPDATE akb_knowledge SET title=?, summary=?, knowledge_json=?, "
                "title_embedding_json=?, summary_embedding_json=?, updated_at=datetime('now') WHERE id=?",
                (
                    new_title, new_summary,
                    json.dumps(_with_trace(payload, row, failed=False), ensure_ascii=False),
                    title_vec, summary_vec, row["id"],
                ),
            )
            if new_title != row["title"] or new_summary != row["summary"]:
                _refresh_knowledge_embeddings(conn, row["id"], new_title, new_summary)
            stats["rewritten"] += 1
        conn.commit()
        return stats
    finally:
        conn.close()
