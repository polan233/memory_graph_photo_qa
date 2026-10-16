"""Per-graph text evidence units (AI semantics, VLM objects, environment, OCR lines, admin address)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

from mgx.graph.common import TEXT_EMBED_MODEL, cosine_similarity, embed_texts
from mgx.graph.schema import ExplorerNode
from mgx.photo_io.admin_schema import admin_address_texts

DEFAULT_MODEL = TEXT_EMBED_MODEL
_AI_SEMANTIC_FIELDS = (("ai_time", "time"), ("ai_location", "location"), ("ai_event", "event"))


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def context_units_from_node(node: ExplorerNode) -> List[Dict[str, Any]]:
    units: List[Dict[str, Any]] = []
    for field, kind in _AI_SEMANTIC_FIELDS:
        text = str(node.payload.get(field) or "").strip()
        if text:
            units.append({"unit_type": "ai_semantic", "alias_kind": kind, "text": text, "payload": {field: text}})
    for obj in node.payload.get("objects") or []:
        text = str(obj).strip()
        if text:
            units.append({"unit_type": "object", "alias_kind": "object", "text": text, "payload": {}})
    environment = str(node.payload.get("environment") or "").strip()
    if environment:
        units.append({"unit_type": "environment", "alias_kind": None, "text": environment, "payload": {}})
    for text in dict.fromkeys(str(t).strip() for t in node.payload.get("text_blocks") or []):
        if text:
            units.append({"unit_type": "ocr", "alias_kind": None, "text": text, "payload": {}})
    admin = (node.payload.get("location") or {}).get("admin") or {}
    for text in admin_address_texts(admin):
        units.append({
            "unit_type": "address", "alias_kind": None, "text": text,
            "payload": {"source": admin.get("source", "")},
        })
    return units


def refresh_context_text_units_for_nodes(
    conn: sqlite3.Connection, nodes: Sequence[ExplorerNode]
) -> Dict[str, int]:
    node_ids = [int(n.node_id) for n in nodes]
    if not node_ids:
        return {"deleted": 0, "inserted": 0}
    marks = ",".join("?" for _ in node_ids)
    deleted = conn.execute(f"DELETE FROM context_text_units WHERE node_id IN ({marks})", node_ids).rowcount
    now = _utc_now_iso()
    rows = [
        (
            int(node.node_id),
            node.photo_id,
            u["unit_type"],
            u["alias_kind"],
            u["text"],
            text_hash(u["text"]),
            json.dumps(u["payload"], ensure_ascii=False),
            now,
        )
        for node in nodes
        for u in context_units_from_node(node)
    ]
    conn.executemany(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text,"
        " text_hash, payload_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return {"deleted": int(deleted or 0), "inserted": len(rows)}


def ensure_context_text_embeddings(
    graph_conn: sqlite3.Connection,
    *,
    model: str = DEFAULT_MODEL,
) -> dict[str, int]:
    rows = graph_conn.execute(
        "SELECT DISTINCT text_hash, text FROM context_text_units "
        "WHERE text_hash != '' AND text != ''"
    ).fetchall()
    if not rows:
        return {"embedded": 0, "skipped": 0}

    cached = {
        str(r[0])
        for r in graph_conn.execute(
            "SELECT text_hash FROM context_text_embeddings WHERE model = ?",
            (str(model),),
        ).fetchall()
    }
    pending = [(str(h), str(t)) for h, t in rows if str(h) not in cached]
    skipped = len(rows) - len(pending)
    if not pending:
        return {"embedded": 0, "skipped": skipped}

    unique_texts = list(dict.fromkeys(t for _, t in pending))
    vectors = embed_texts(unique_texts)
    by_text = {
        text: [float(x) for x in vec]
        for text, vec in zip(unique_texts, vectors)
        if vec
    }
    now = _utc_now_iso()
    embedded = 0
    for h, text in pending:
        emb = by_text.get(text)
        if not emb:
            skipped += 1
            continue
        graph_conn.execute(
            "INSERT INTO context_text_embeddings "
            "(text_hash, model, embedding_json, updated_at) VALUES (?, ?, ?, ?)",
            (h, str(model), json.dumps(emb, ensure_ascii=False), now),
        )
        embedded += 1
    return {"embedded": embedded, "skipped": skipped}


def _search_filters_sql(
    *,
    alias_kinds: Sequence[str] | None,
    unit_types: Sequence[str] | None,
    table_prefix: str = "",
) -> tuple[list[str], list[Any]]:
    prefix = f"{table_prefix}." if table_prefix else ""
    conditions: list[str] = []
    params: list[Any] = []
    if alias_kinds:
        marks = ",".join("?" for _ in alias_kinds)
        conditions.append(f"{prefix}alias_kind IN ({marks})")
        params.extend(alias_kinds)
    if unit_types:
        marks = ",".join("?" for _ in unit_types)
        conditions.append(f"{prefix}unit_type IN ({marks})")
        params.extend(unit_types)
    return conditions, params


def search_context_text_units_by_embedding(
    graph_conn: sqlite3.Connection,
    query_vector: Sequence[float],
    *,
    model: str = DEFAULT_MODEL,
    alias_kinds: Sequence[str] | None = None,
    unit_types: Sequence[str] | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    if not query_vector:
        return []
    filter_conditions, filter_params = _search_filters_sql(
        alias_kinds=alias_kinds, unit_types=unit_types, table_prefix="u"
    )
    where = f"WHERE {' AND '.join(filter_conditions)}" if filter_conditions else ""
    rows = graph_conn.execute(
        f"""
        SELECT u.id, u.photo_id, u.node_id, u.unit_type, u.alias_kind,
               u.text, u.payload_json, e.embedding_json
        FROM context_text_units u
        INNER JOIN context_text_embeddings e
          ON e.text_hash = u.text_hash AND e.model = ?
        {where}
        """,
        [str(model), *filter_params],
    ).fetchall()

    query_vec = [float(x) for x in query_vector]
    scored: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        embedding = json.loads(str(row[7])) if row[7] else []
        score = cosine_similarity(query_vec, embedding)
        payload = json.loads(str(row[6])) if row[6] else {}
        if not isinstance(payload, dict):
            payload = {}
        scored.append(
            (
                score,
                {
                    "id": int(row[0]),
                    "photo_id": row[1],
                    "node_id": int(row[2]),
                    "unit_type": str(row[3]),
                    "alias_kind": row[4],
                    "text": str(row[5]),
                    "score": float(score),
                    "payload": payload,
                },
            )
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in scored[: int(limit)]]
