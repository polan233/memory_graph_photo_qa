"""Text alias embedding coarse filter — finds candidate alias pairs before LLM confirmation."""

from __future__ import annotations

import json
from typing import Any

from mgx.graph.common import cosine_similarity


def find_alias_candidates_by_embedding(
    graph_conn,
    *,
    kind: str,
    threshold: float = 0.85,
    model: str = "text-embedding-v4",
) -> list[dict[str, Any]]:
    """
    Coarse filter: find alias pairs (same kind) whose embeddings are similar.
    Returns list of {text_a, text_b, similarity}.
    Does NOT merge — LLM confirmation is a separate step.
    """
    rows = graph_conn.execute(
        """
        SELECT ctu.id, ctu.text, ctu.text_hash, cte.embedding_json
        FROM context_text_units ctu
        JOIN context_text_embeddings cte ON cte.text_hash = ctu.text_hash AND cte.model = ?
        WHERE ctu.unit_type = 'alias' AND ctu.alias_kind = ?
    """,
        (model, kind),
    ).fetchall()

    # Deduplicate by text
    text_embs: dict[str, list[float]] = {}
    for row in rows:
        text = row["text"]
        if text not in text_embs:
            emb = row["embedding_json"]
            if isinstance(emb, str):
                emb = json.loads(emb)
            text_embs[text] = emb

    texts = list(text_embs.keys())
    candidates = []
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            sim = cosine_similarity(text_embs[texts[i]], text_embs[texts[j]])
            if sim > threshold:
                candidates.append(
                    {"text_a": texts[i], "text_b": texts[j], "similarity": round(sim, 4)}
                )
    return candidates


def llm_confirm_alias_merges(
    candidates: list[dict[str, Any]],
    *,
    kind: str,
    alias_contexts: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Send candidate alias pairs to LLM for semantic confirmation.
    Returns confirmed merge groups: [{canonical, variant_texts[], reason}]
    """
    if not candidates:
        return []

    from mgx.llm import invoke_engine_json
    from mgx.llm import QwenEngine, topic_text_model

    engine = QwenEngine(model_name=topic_text_model())

    # Build prompt with candidate pairs + context
    pairs_text = "\n".join(
        f'- "{c["text_a"]}" ↔ "{c["text_b"]}" (embedding similarity: {c["similarity"]:.2f})'
        for c in candidates
    )

    kind_label = {"time": "时间", "location": "地点", "event": "事件"}.get(kind, kind)
    prompt = f"""
你是一个个人记忆知识库的规范化助手。下面是从照片推断出的{kind_label}标签，其中一些可能是对同一概念的不同表述。

以下是 embedding 相似度较高的候选标签对。请判断哪些对确实指代同一概念，应该合并：

{pairs_text}

合并准则：
- 只有指代同一件事/同一时期/同一地点的标签才应该合并
- 上下级关系（如"闵行区" ⊂ "上海"）不合并
- 相近但有区别的概念（如"苏州旅行"和"回沪时间"）不合并

返回 JSON：
{{
  "merge_groups": [
    {{
      "canonical": "<规范化名称，选最高频或表述最完整的>",
      "variants": ["<变体1>", "<变体2>", ...],
      "reason": "<简短合并理由，一句话>"
    }}
  ]
}}

如果没有需要合并的对，返回 {{"merge_groups": []}}。
只输出一个符合格式的 JSON 对象，不要 markdown 代码块外的文字。
""".strip()

    response = invoke_engine_json(
        engine,
        prompt,
        max_retries=3,
        output_language="zh",
    )
    data = response.get("json") or {}
    merge_groups = data.get("merge_groups", [])

    result = []
    for mg in merge_groups:
        result.append({
            "canonical": mg.get("canonical", ""),
            "variant_texts": mg.get("variants", []),
            "reason": mg.get("reason", ""),
        })
    return result
