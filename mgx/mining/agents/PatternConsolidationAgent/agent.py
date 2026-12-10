from __future__ import annotations

import json, re, sqlite3
from typing import Any

from mgx.graph.common import embed_texts


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _person_ids(text: str) -> set:
    return set(re.findall(r"人物#\d+", text or ""))


def _dedupe_new_patterns(new_patterns, *, threshold: float = 0.88, sim_fn=None):
    """同批新 pattern 内去重：同 source + 标题 embedding 相似 ≥ threshold 时保留 confidence 高者。
    双方提及的人物集合不同（人物#N 不一致）时永不合并。sim_fn 可注入（测试用），默认标题向量余弦。
    贪心非传递语义：若 A~B、B~C 而 A!~C，则 B 被 drop 而 C 保留，结果依赖 confidence 排序。
    同批阈值 0.88 低于新旧合并阈值 0.92 是有意选择：同批重复应更积极地合并。"""
    if len(new_patterns) < 2:
        return list(range(len(new_patterns))), set()
    embs = embed_texts([p["title"] for p in new_patterns]) if sim_fn is None else None

    def sim(i, j):
        return sim_fn(i, j) if sim_fn else _cosine_similarity(embs[i], embs[j])

    order = sorted(range(len(new_patterns)),
                   key=lambda i: -(float(new_patterns[i].get("confidence") or 0.5)))
    kept, dropped = [], set()
    for i in order:
        if i in dropped:
            continue
        ki = new_patterns[i].get("knowledge_json", {}) or {}
        persons_i = _person_ids(new_patterns[i].get("title", "") + " " + new_patterns[i].get("summary", ""))
        for j in order:
            if j == i or j in dropped:
                continue
            kj = new_patterns[j].get("knowledge_json", {}) or {}
            if kj.get("source", "") != ki.get("source", ""):
                continue
            persons_j = _person_ids(new_patterns[j].get("title", "") + " " + new_patterns[j].get("summary", ""))
            if persons_i and persons_j and persons_i != persons_j:
                continue
            if sim(i, j) >= threshold:
                dropped.add(j)
        kept.append(i)
    return kept, dropped


def _load_existing_patterns(graph_conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = graph_conn.execute(
        "SELECT id, title, summary, knowledge_json, confidence, title_embedding_json, created_at "
        "FROM akb_knowledge WHERE knowledge_type='pattern'"
    ).fetchall()
    return [dict(r) for r in rows]


def _insert_pattern(graph_conn: sqlite3.Connection, pattern: dict[str, Any]) -> None:
    import uuid
    pid = pattern.get("id") or f"pt_{uuid.uuid4().hex[:12]}"
    title_vec = embed_texts([pattern["title"]])[0]
    graph_conn.execute(
        "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, confidence, title_embedding_json, created_at) "
        "VALUES (?, 'pattern', ?, ?, ?, ?, ?, datetime('now'))",
        (pid, pattern["title"], pattern["summary"], json.dumps(pattern.get("knowledge_json", {}), ensure_ascii=False),
         pattern.get("confidence", 0.5), json.dumps(title_vec)),
    )
    graph_conn.commit()


def _update_pattern(graph_conn: sqlite3.Connection, pattern_id: str, pattern: dict[str, Any]) -> None:
    title_vec = embed_texts([pattern["title"]])[0]
    graph_conn.execute(
        "UPDATE akb_knowledge SET title=?, summary=?, knowledge_json=?, confidence=?, title_embedding_json=?, updated_at=datetime('now') "
        "WHERE id=?",
        (pattern["title"], pattern["summary"], json.dumps(pattern.get("knowledge_json", {}), ensure_ascii=False),
         pattern.get("confidence", 0.5), json.dumps(title_vec), pattern_id),
    )
    graph_conn.commit()


def merge_patterns(
    graph_conn: sqlite3.Connection,
    new_patterns: list[dict[str, Any]],
    *,
    similarity_threshold: float = 0.92,
) -> dict[str, int]:
    """合并新旧 patterns，写入 akb_knowledge。

    Args:
        graph_conn: 图谱 DB 连接
        new_patterns: [{title, summary, knowledge_json, confidence, ...}, ...]
        similarity_threshold: 嵌入相似度阈值

    Returns:
        {"merged": N, "new": M, "superseded": K, "kept": J, "deduped": D}
    """
    existing = _load_existing_patterns(graph_conn)

    # 对所有新旧 patterns 生成 embedding
    all_titles = [p["title"] for p in existing] + [p["title"] for p in new_patterns]
    if not all_titles:
        return {"merged": 0, "new": 0, "superseded": 0, "kept": 0, "deduped": 0}

    all_embeddings = embed_texts(all_titles)
    existing_embs = all_embeddings[:len(existing)]
    new_embs = all_embeddings[len(existing):]

    # 同批新 pattern 先去重（复用 new_embs，不再重复 embedding）
    kept_idx, dropped = _dedupe_new_patterns(
        new_patterns, sim_fn=lambda i, j: _cosine_similarity(new_embs[i], new_embs[j])
    )

    merged = 0
    superseded = 0
    new_count = 0
    used_new = set()

    for i in kept_idx:
        new_p = new_patterns[i]
        best_sim = 0.0
        best_j = -1
        for j, old_p in enumerate(existing):
            sim = _cosine_similarity(new_embs[i], existing_embs[j])
            if sim > best_sim:
                best_sim = sim
                best_j = j

        if best_sim >= similarity_threshold and best_j >= 0:
            old_p = existing[best_j]
            old_conf = float(old_p.get("confidence") or 0.5)
            new_conf = float(new_p.get("confidence") or 0.5)
            old_kj = json.loads(old_p.get("knowledge_json") or "{}") if isinstance(old_p.get("knowledge_json"), str) else (old_p.get("knowledge_json") or {})
            new_kj = new_p.get("knowledge_json", {})
            old_source = old_kj.get("source", "unknown")
            new_source = new_kj.get("source", "unknown")

            if new_conf >= old_conf:
                # 合并：保留旧 id，更新内容，source 追加
                merged_kj = dict(new_kj)
                merged_kj["source"] = old_source if old_source == new_source else f"{old_source}+{new_source}"
                _update_pattern(graph_conn, old_p["id"], {**new_p, "knowledge_json": merged_kj})
                merged += 1
            else:
                # 旧版本置信度更高，不更新，新版本被跳过
                superseded += 1
            used_new.add(i)

    # 插入全新的 patterns
    for i in kept_idx:
        if i not in used_new:
            _insert_pattern(graph_conn, new_patterns[i])
            new_count += 1

    # 旧 patterns 无对应新的 → 保留
    kept = len(existing)

    return {"merged": merged, "new": new_count, "superseded": superseded, "kept": kept, "deduped": len(dropped)}


class PatternConsolidationAgent:
    """通用 Pattern 合并/去重/矛盾检测 Agent。"""

    def __init__(self, graph_db_path: str):
        self._graph_db_path = graph_db_path

    def merge(self, new_patterns: list[dict[str, Any]]) -> dict[str, int]:
        import sqlite3
        from mgx.graph.schema import connect_graph_db
        with connect_graph_db(self._graph_db_path) as graph_conn:
            graph_conn.row_factory = sqlite3.Row
            return merge_patterns(graph_conn, new_patterns)
