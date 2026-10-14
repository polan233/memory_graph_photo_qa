"""Pairwise edge builders for the explorer graph (object_edge replaces SAM edges)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mgx.graph.address_similarity import admin_similarity
from mgx.graph.common import (
    best_text_match,
    cosine_similarity,
    day_vector,
    ensure_text_embeddings,
    normalize_text,
    season_similarity,
    text_similarity,
    year_similarity,
)
from mgx.graph.schema import EDGE_TABLES, ExplorerNode, edge_min_weight


def insert_edge(
    conn: sqlite3.Connection,
    table_name: str,
    source_node_id: int,
    target_node_id: int,
    weight: float,
    props: Optional[Mapping[str, Any]] = None,
) -> bool:
    if weight < edge_min_weight(table_name):
        return False
    conn.execute(
        f"INSERT INTO {table_name} (id, source_node_id, target_node_id, weight, props_json)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            str(uuid.uuid4()),
            int(source_node_id),
            int(target_node_id),
            float(weight),
            json.dumps(dict(props), ensure_ascii=False) if props else None,
        ),
    )
    return True


def insert_person_edge(
    conn: sqlite3.Connection,
    source_node_id: int,
    target_node_id: int,
    source_face_id: str,
    target_face_id: str,
    weight: float,
) -> bool:
    if weight < edge_min_weight("person_edge"):
        return False
    conn.execute(
        "INSERT INTO person_edge (id, source_node_id, target_node_id,"
        " source_face_id, target_face_id, weight, props_json) VALUES (?, ?, ?, ?, ?, ?, NULL)",
        (
            str(uuid.uuid4()),
            int(source_node_id),
            int(target_node_id),
            str(source_face_id),
            str(target_face_id),
            float(weight),
        ),
    )
    return True


def table_edge_count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])


def edge_count(conn: sqlite3.Connection) -> int:
    return sum(table_edge_count(conn, name) for name in EDGE_TABLES)


def build_time_edges(conn: sqlite3.Connection, left: ExplorerNode, right: ExplorerNode) -> None:
    lt, rt = left.payload.get("time") or {}, right.payload.get("time") or {}
    parts = [lt.get(k) for k in ("year", "month", "day")] + [rt.get(k) for k in ("year", "month", "day")]
    if not all(isinstance(v, int) for v in parts):
        return
    ly, lm, ld, ry, rm, rd = parts

    year_w = year_similarity(ly, ry)
    insert_edge(conn, "time_year_edge", left.node_id, right.node_id, year_w, {"delta_year": abs(ly - ry)})
    season_w = season_similarity(lm, rm)
    insert_edge(conn, "time_season_edge", left.node_id, right.node_id, season_w)
    insert_edge(conn, "time_month_edge", left.node_id, right.node_id, year_w * season_w)
    day_w = year_w * cosine_similarity(day_vector(lm, ld), day_vector(rm, rd))
    insert_edge(conn, "time_day_edge", left.node_id, right.node_id, day_w)


def build_address_edge(
    conn: sqlite3.Connection,
    left: ExplorerNode,
    right: ExplorerNode,
    text_cache: Dict[str, List[float]],
) -> None:
    """Admin hierarchy similarity when both nodes have an admin, else text similarity of `location.full`."""
    l_loc, r_loc = left.payload.get("location") or {}, right.payload.get("location") or {}
    l_admin, r_admin = l_loc.get("admin") or {}, r_loc.get("admin") or {}
    result = admin_similarity(l_admin, r_admin)
    if result is None:
        l_full, r_full = str(l_loc.get("full") or ""), str(r_loc.get("full") or "")
        if normalize_text(l_full) and normalize_text(r_full):
            insert_edge(conn, "address_edge", left.node_id, right.node_id, text_similarity(l_full, r_full, text_cache))
        return
    props = {k: result[k] for k in ("match_level", "matched_field", "mismatch", "city", "district", "adcode") if k in result}
    props["sources"] = sorted({a["source"] for a in (l_admin, r_admin) if a.get("source")})
    insert_edge(conn, "address_edge", left.node_id, right.node_id, result["admin_sim"], props)


def build_person_edges(conn: sqlite3.Connection, left: ExplorerNode, right: ExplorerNode) -> None:
    for lf in (left.payload.get("people") or {}).get("faces") or []:
        for rf in (right.payload.get("people") or {}).get("faces") or []:
            if not (lf.get("embedding") and rf.get("embedding")):
                continue
            insert_person_edge(
                conn,
                left.node_id,
                right.node_id,
                lf["face_id"],
                rf["face_id"],
                cosine_similarity(lf["embedding"], rf["embedding"]),
            )


def build_vision_edge(conn: sqlite3.Connection, left: ExplorerNode, right: ExplorerNode) -> None:
    l_emb, r_emb = left.payload.get("photo_embedding"), right.payload.get("photo_embedding")
    if l_emb and r_emb:
        insert_edge(conn, "vision_edge", left.node_id, right.node_id, cosine_similarity(l_emb, r_emb))


def build_ai_semantic_edges(
    conn: sqlite3.Connection,
    left: ExplorerNode,
    right: ExplorerNode,
    text_cache: Dict[str, List[float]],
) -> None:
    for field, table in (
        ("ai_time", "ai_time_edge"),
        ("ai_location", "ai_location_edge"),
        ("ai_event", "ai_event_edge"),
        ("environment", "environment_edge"),
    ):
        l_text, r_text = str(left.payload.get(field) or ""), str(right.payload.get(field) or "")
        if normalize_text(l_text) and normalize_text(r_text):
            insert_edge(conn, table, left.node_id, right.node_id, text_similarity(l_text, r_text, text_cache))


def build_object_edges(
    conn: sqlite3.Connection,
    left: ExplorerNode,
    right: ExplorerNode,
    text_cache: Dict[str, List[float]],
) -> None:
    """Edge weight = best embedding similarity between the two nodes' VLM object names."""
    left_objects = left.payload.get("objects") or []
    right_objects = right.payload.get("objects") or []
    if not left_objects or not right_objects:
        return
    score, pair = best_text_match(left_objects, right_objects, text_cache)
    if pair:
        insert_edge(conn, "object_edge", left.node_id, right.node_id, score, {"matched": [list(pair)]})


def warmup_text_embeddings(nodes: Sequence[ExplorerNode], text_cache: Dict[str, List[float]]) -> None:
    texts: List[str] = []
    for node in nodes:
        payload = node.payload
        texts.append(str((payload.get("location") or {}).get("full") or ""))
        texts.extend(str(payload.get(f) or "") for f in ("ai_time", "ai_location", "ai_event", "environment"))
        texts.extend(payload.get("objects") or [])
    ensure_text_embeddings(texts, text_cache)


def build_edges(conn: sqlite3.Connection, nodes: Sequence[ExplorerNode]) -> None:
    text_cache: Dict[str, List[float]] = {}
    warmup_text_embeddings(nodes, text_cache)
    for i, left in enumerate(nodes):
        for right in nodes[i + 1 :]:
            build_time_edges(conn, left, right)
            build_address_edge(conn, left, right, text_cache)
            build_person_edges(conn, left, right)
            build_vision_edge(conn, left, right)
            build_ai_semantic_edges(conn, left, right, text_cache)
            build_object_edges(conn, left, right, text_cache)
