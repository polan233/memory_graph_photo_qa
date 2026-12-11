"""Contextual Pattern Mining Agent — Phase 2 MCP 工具实现。

3 个工具：
- get_raw_findings (读取 Phase 1 结果)
- cross_analyze (复用 Stable 的交叉统计)
- output_contextual_pattern (持久化)
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from claude_agent_sdk import create_sdk_mcp_server, tool
from mgx.mining.agents.StablePatternMiningAgent.tools import _cross_analyze


def _output_contextual_pattern(conn, raw_findings: list, args: dict) -> dict:
    from mgx.graph.common import embed_texts

    title = str(args.get("title", "")).strip()
    summary = str(args.get("summary", "")).strip()
    condition_dim = str(args.get("condition_dim", "")).strip()
    condition_value = str(args.get("condition_value", "")).strip()
    action_dim = str(args.get("action_dim", "")).strip()
    action_value = str(args.get("action_value", "")).strip()
    observed_ratio = str(args.get("observed_ratio", "")).strip()
    confidence = float(args.get("confidence", 0.7))
    evidence = str(args.get("evidence", "")).strip()
    source_seeds = args.get("source_seeds", [])

    if not title or not summary or not condition_dim or not action_dim:
        return {"error": "title/summary/condition_dim/action_dim 不能为空。"}
    taken = conn.execute(
        "SELECT 1 FROM akb_knowledge WHERE knowledge_type='pattern' AND title=? LIMIT 1",
        (title,),
    ).fetchone()
    if taken:
        return {"saved": False, "reason": "title exists", "title": title}

    k_id = f"cp_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    knowledge_data = {
        "title": title,
        "summary": summary,
        "condition_dim": condition_dim,
        "condition_value": condition_value,
        "action_dim": action_dim,
        "action_value": action_value,
        "observed_ratio": observed_ratio,
        "evidence": evidence,
        "source_seeds": source_seeds,
        "source": "contextual",
    }

    title_vec = embed_texts([title])[0]
    title_embedding_json = json.dumps(title_vec)

    conn.execute(
        "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, confidence, title_embedding_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (k_id, "pattern", title, summary, json.dumps(knowledge_data, ensure_ascii=False), confidence, title_embedding_json, now),
    )
    conn.commit()
    return {"saved": True, "id": k_id, "title": title}


_FINDING_KEYS = (
    "title", "condition_dim", "condition_value", "action_dim", "action_value",
    "strength", "summary", "confidence",
)
_RAW_PAGE_SIZE = 16


def _compact_seed(seed: dict) -> dict:
    findings = []
    for item in seed.get("findings") or []:
        if isinstance(item, dict):
            findings.append({key: item.get(key) for key in _FINDING_KEYS})
    return {
        "seed_label": seed.get("seed_label"),
        "seed_kind": seed.get("seed_kind"),
        "photo_count": seed.get("photo_count"),
        "findings": findings,
    }


def _get_raw_findings(raw_findings: list, args: dict) -> dict:
    offset = max(0, int(args.get("offset") or 0))
    limit = int(args.get("limit") or _RAW_PAGE_SIZE)
    limit = min(max(limit, 1), _RAW_PAGE_SIZE)
    page = [_compact_seed(seed) for seed in raw_findings[offset:offset + limit]]
    next_offset = offset + limit if offset + limit < len(raw_findings) else None
    return {
        "total_seeds": len(raw_findings),
        "offset": offset,
        "limit": limit,
        "next_offset": next_offset,
        "findings": page,
    }


def build_contextual_synthesis_mcp_server(raw_findings: list, graph_db_path: str):
    import sqlite3
    from mgx.graph.schema import connect_graph_db

    def _connect():
        conn = connect_graph_db(graph_db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _make_tool(name, description, param_schema, impl_fn):
        async def wrapper(args):
            conn = _connect()
            try:
                result = impl_fn(conn, args)
                return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
            finally:
                conn.close()
        return tool(name, description, param_schema)(wrapper)

    raw_findings_tool = _make_tool(
        "get_raw_findings",
        "分页读取 Phase 1 的 raw findings。一次最多 8 个 seed。从 offset=0 开始，按返回的 next_offset 继续，直到 next_offset 为空。",
        {"offset": int, "limit": int},
        lambda conn, args: _get_raw_findings(raw_findings, args),
    )

    cross_tool = _make_tool(
        "cross_analyze",
        "两维度交叉统计分析。维度名: person/time_season/time_weekday/time_of_day/location_ai_type/activity_cluster:<id>。示例: cross_analyze('person','activity_cluster:c0194')",
        {"dim_a": str, "dim_b": str},
        lambda conn, args: _cross_analyze(conn, args),
    )

    output_tool = _make_tool(
        "output_contextual_pattern",
        "保存一条情境规律到数据库。参数: title(2-15字), summary(1-3句含数字总结), condition_dim, condition_value, action_dim, action_value, observed_ratio(如'62%(25/40)'), confidence(0.55-0.95), evidence(推理依据), source_seeds(来源seed列表)。",
        {
            "title": str, "summary": str,
            "condition_dim": str, "condition_value": str,
            "action_dim": str, "action_value": str,
            "observed_ratio": str, "confidence": float,
            "evidence": str, "source_seeds": list,
        },
        lambda conn, args: _output_contextual_pattern(conn, raw_findings, args),
    )

    return create_sdk_mcp_server(name="contextual_synthesis", version="0.1.0", tools=[raw_findings_tool, cross_tool, output_tool])
