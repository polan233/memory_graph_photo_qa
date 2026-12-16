"""Memory-graph evidence for one question: per-field domains over graph.db, cross selection, edge expansion, knowledge."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from mgx.ask.index import GRAPH_KNOWLEDGE_TYPES, graph_unit_vectors, search_knowledge, top_scores
from mgx.ask.plan import domain_queries
from mgx.ask.select import candidate_pool, constraint_photo_ids, domain_scores, select_photos
from mgx.graph.schema import NODE_TYPE_MEMORY, connect_graph_db
from mgx.mining.labels import photo_persons
from mgx.retrieve.nl import _place_match, _time_struct_hits, cross_select_photos

DOMAIN_LIMIT = 30
SEED_COUNT = 5
ADDRESS_EDGE_MIN_WEIGHT = 0.85

_EVENT_UNITS = [("ai_semantic", "event"), ("alias", "event")]
_UNIT_KINDS = {
    "main": _EVENT_UNITS,
    "event": _EVENT_UNITS,
    "environment": [("environment", None)],
    "objects": [("object", None)],
    "fuzzy_time": [("ai_semantic", "time"), ("alias", "time")],
    "text": [("ocr", None)],
}
_DOMAIN_EDGES = {
    "location": "address_edge",
    "main": "ai_event_edge",
    "event": "ai_event_edge",
    "environment": "environment_edge",
    "objects": "object_edge",
    "fuzzy_time": "ai_time_edge",
    "time_range": "time_day_edge",
    "people": "person_edge",
}


def ask_edge_min_weight() -> float:
    """Effective non-address edge threshold (`MGX_ASK_EDGE_MIN_WEIGHT`, default 0.8)."""
    return float(os.getenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.8"))


def _edge_min_weight(table: str) -> float:
    if table == "address_edge":
        return ADDRESS_EDGE_MIN_WEIGHT
    return ask_edge_min_weight()


def _squash(text: str) -> str:
    return "".join(str(text).split())


def people_hits(conn: sqlite3.Connection, names: list[str]) -> dict[int, float]:
    wanted = {_squash(n) for n in names}
    return {pid: 1.0 for pid, labels in photo_persons(conn).items() if wanted & {_squash(label) for label in labels}}


_ADDRESS_KINDS = [("address", None), ("alias", "location")]


def location_hits(conn: sqlite3.Connection, address: str, vec: list[float]) -> dict[int, float]:
    text = (address or "").strip()
    if not text:
        return {}
    lexical = {
        int(pid)
        for pid, unit in conn.execute(
            "SELECT photo_id, text FROM context_text_units WHERE photo_id IS NOT NULL AND unit_type = 'address'"
        )
        if _place_match(text, unit)
    }
    if lexical:
        return {pid: 1.0 for pid in lexical}
    keys, matrix = graph_unit_vectors(conn, _ADDRESS_KINDS)
    return top_scores(keys, matrix, [vec], DOMAIN_LIMIT)


def graph_domains(conn: sqlite3.Connection, plan: dict[str, Any], qvec: dict[str, list[float]]) -> dict[str, dict[int, float]]:
    hits: dict[str, dict[int, float]] = {}
    for domain, texts in domain_queries(plan).items():
        if domain == "location":
            hits[domain] = location_hits(conn, texts[0], qvec[texts[0]])
        else:
            keys, matrix = graph_unit_vectors(conn, _UNIT_KINDS[domain])
            hits[domain] = top_scores(keys, matrix, [qvec[t] for t in texts], DOMAIN_LIMIT)
    if plan["time_range"]:
        hits["time_range"] = _time_struct_hits(conn, plan["time_range"])
    if plan["people"]:
        hits["people"] = people_hits(conn, plan["people"])
    return hits


def expand_by_edges(
    conn: sqlite3.Connection,
    seeds: list[int],
    *,
    domains: Iterable[str],
    exclude: set[int],
    allowed: set[int] | None,
    limit: int,
) -> list[dict]:
    """Neighbours of the seed photos along the edge tables of the active domains; score = sum of per-(edge, seed) max weight."""
    rows = conn.execute("SELECT id, photo_id FROM nodes WHERE type=? AND photo_id IS NOT NULL", (NODE_TYPE_MEMORY,)).fetchall()
    node_of = {int(r[1]): int(r[0]) for r in rows}
    photo_of = {int(r[0]): int(r[1]) for r in rows}
    seed_nodes = {node_of[p]: p for p in seeds if p in node_of}
    if not seed_nodes or limit <= 0:
        return []
    marks = ",".join("?" * len(seed_nodes))
    best: dict[tuple[str, int, int], float] = {}
    for table in sorted({_DOMAIN_EDGES[d] for d in domains if d in _DOMAIN_EDGES}):
        edges = conn.execute(
            f"SELECT source_node_id, target_node_id, weight FROM {table} "
            f"WHERE weight >= ? AND (source_node_id IN ({marks}) OR target_node_id IN ({marks}))",
            [_edge_min_weight(table), *seed_nodes, *seed_nodes],
        ).fetchall()
        for src, dst, weight in edges:
            for a, b in ((int(src), int(dst)), (int(dst), int(src))):
                neighbor = photo_of.get(b)
                if a not in seed_nodes or neighbor is None or neighbor in exclude:
                    continue
                if allowed is not None and neighbor not in allowed:
                    continue
                key = (table, seed_nodes[a], neighbor)
                best[key] = max(best.get(key, 0.0), float(weight))
    scores: dict[int, float] = {}
    via: dict[int, list[dict]] = {}
    for (table, seed, neighbor), weight in best.items():
        scores[neighbor] = scores.get(neighbor, 0.0) + weight
        via.setdefault(neighbor, []).append({"edge": table, "from_photo_id": seed, "weight": round(weight, 4)})
    ranked = sorted(scores, key=scores.__getitem__, reverse=True)[:limit]
    return [
        {
            "photo_id": pid,
            "matched_domains": {},
            "expanded": True,
            "expand_score": round(scores[pid], 4),
            "via": sorted(via[pid], key=lambda v: -v["weight"]),
        }
        for pid in ranked
    ]


def _photo_details(conn: sqlite3.Connection, photo_ids: list[int]) -> dict[int, dict]:
    if not photo_ids:
        return {}
    rows = conn.execute(
        f"SELECT photo_id, payload_json FROM nodes WHERE type=? AND photo_id IN ({','.join('?' * len(photo_ids))})",
        [NODE_TYPE_MEMORY, *photo_ids],
    ).fetchall()
    out = {}
    for r in rows:
        payload = json.loads(r[1] or "{}")
        out[int(r[0])] = {
            "image_path": payload.get("image_path") or "",
            "time": (payload.get("time") or {}).get("absolute") or "",
            "location": (payload.get("location") or {}).get("full") or "",
            "text": payload.get("ai_event") or "",
            "ocr": payload.get("all_text") or "\n".join(payload.get("text_blocks") or []),
        }
    return out


def graph_evidence(
    db_path: Path,
    plan: dict[str, Any],
    qvec: dict[str, list[float]],
    *,
    photo_limit: int,
    expand_limit: int,
    knowledge_limit: int,
    knowledge_min_score: float = 0.0,
) -> dict[str, Any]:
    conn = connect_graph_db(db_path)
    try:
        hits = graph_domains(conn, plan, qvec)
        photos = select_photos(hits, limit=photo_limit)
        selected = [p["photo_id"] for p in photos]
        allowed = constraint_photo_ids(hits)
        photos += expand_by_edges(
            conn, selected[:SEED_COUNT], domains=hits.keys(), exclude=set(selected), allowed=allowed, limit=expand_limit
        )
        legacy_seeds = cross_select_photos(hits, nl_key="main", limit=8)[:SEED_COUNT]
        if legacy_seeds != selected[:SEED_COUNT]:
            photos += expand_by_edges(
                conn, legacy_seeds, domains=hits.keys(),
                exclude={p["photo_id"] for p in photos}, allowed=allowed, limit=expand_limit,
            )
        details = _photo_details(conn, [p["photo_id"] for p in photos])
        photos = [{**p, **details.get(p["photo_id"], {})} for p in photos]
        pool = candidate_pool(hits)
        for photo in photos:
            pid = photo["photo_id"]
            photo["matched_domains"] = domain_scores(hits, pid)
            photo["in_pool"] = pid in pool
        main_vecs = [qvec[t] for t in domain_queries(plan)["main"]]
        knowledge = search_knowledge(
            conn, GRAPH_KNOWLEDGE_TYPES, main_vecs, knowledge_limit, min_score=knowledge_min_score
        )
    finally:
        conn.close()
    return {"photos": photos, "knowledge": knowledge, "domain_hits": {d: len(h) for d, h in hits.items()}}
