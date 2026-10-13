"""Per-graph text evidence units (AI semantics and VLM objects)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence

from mgx.graph.schema import ExplorerNode

_AI_SEMANTIC_FIELDS = (("ai_time", "time"), ("ai_location", "location"), ("ai_event", "event"))


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
    return units


def refresh_context_text_units_for_nodes(
    conn: sqlite3.Connection, nodes: Sequence[ExplorerNode]
) -> Dict[str, int]:
    node_ids = [int(n.node_id) for n in nodes]
    if not node_ids:
        return {"deleted": 0, "inserted": 0}
    marks = ",".join("?" for _ in node_ids)
    deleted = conn.execute(f"DELETE FROM context_text_units WHERE node_id IN ({marks})", node_ids).rowcount
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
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
