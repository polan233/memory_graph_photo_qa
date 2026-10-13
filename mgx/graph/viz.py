"""Graph stats and seed expand for experiment UI (object_edge aware, no SAM)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Sequence

from mgx.config import DATA_ROOT
from mgx.graph.schema import EDGE_TABLES, connect_graph_db
from mgx.photo_io.manifest import run_dir


def _graph_path(run_id: str, *, data_root: Path | None = None) -> Path:
    return run_dir(run_id, data_root=data_root or DATA_ROOT) / "graph.db"


def _parse_payload(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _selected_edge_types(edge_types: Sequence[str] | None) -> list[str]:
    if not edge_types:
        return list(EDGE_TABLES)
    selected: list[str] = []
    seen: set[str] = set()
    for raw in edge_types:
        name = str(raw or "").strip()
        if name in EDGE_TABLES and name not in seen:
            selected.append(name)
            seen.add(name)
    return selected or list(EDGE_TABLES)


def load_edge_stats(db_path: str | Path) -> dict[str, int]:
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"graph.db not found: {path}")
    stats: dict[str, int] = {}
    with sqlite3.connect(str(path)) as conn:
        conn.row_factory = sqlite3.Row
        for table in EDGE_TABLES:
            row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
            stats[table] = int(row["c"] if row else 0)
    return stats


def graph_stats(run_id: str, *, data_root: Path | None = None) -> dict[str, Any]:
    path = _graph_path(run_id, data_root=data_root)
    if not path.exists():
        return {"run_id": run_id, "node_count": 0, "edge_stats": {}, "exists": False}
    conn = connect_graph_db(path)
    try:
        node_count = int(
            conn.execute("SELECT COUNT(*) FROM nodes WHERE type='memory'").fetchone()[0]
        )
        edge_stats = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in EDGE_TABLES}
    finally:
        conn.close()
    return {
        "run_id": run_id,
        "node_count": node_count,
        "edge_stats": edge_stats,
        "exists": True,
    }


def _load_edges(
    conn: sqlite3.Connection,
    *,
    selected_types: Sequence[str],
    min_weight: float,
) -> list[dict[str, Any]]:
    threshold = float(min_weight or 0.0)
    edges: list[dict[str, Any]] = []
    for table_name in selected_types:
        if table_name == "person_edge":
            rows = conn.execute(
                """
                SELECT id, source_node_id, target_node_id, source_face_id, target_face_id, weight
                FROM person_edge WHERE weight >= ?
                """,
                (threshold,),
            ).fetchall()
            for row in rows:
                edges.append(
                    {
                        "id": str(row["id"]),
                        "source": int(row["source_node_id"]),
                        "target": int(row["target_node_id"]),
                        "weight": float(row["weight"]),
                        "edge_type": table_name,
                        "source_face_id": str(row["source_face_id"] or ""),
                        "target_face_id": str(row["target_face_id"] or ""),
                    }
                )
            continue
        rows = conn.execute(
            f"""
            SELECT id, source_node_id, target_node_id, weight, props_json
            FROM {table_name} WHERE weight >= ?
            """,
            (threshold,),
        ).fetchall()
        for row in rows:
            item = {
                "id": str(row["id"]),
                "source": int(row["source_node_id"]),
                "target": int(row["target_node_id"]),
                "weight": float(row["weight"]),
                "edge_type": table_name,
            }
            if table_name == "object_edge" and row["props_json"]:
                item["props"] = json.loads(row["props_json"])
            edges.append(item)
    return edges


def _node_card(row, payload: dict[str, Any]) -> dict[str, Any]:
    objects = payload.get("objects") or []
    if not isinstance(objects, list):
        objects = []
    return {
        "id": int(row["id"]),
        "photo_id": int(row["photo_id"]) if row["photo_id"] is not None else None,
        "image_path": str(payload.get("image_path") or ""),
        "ai_time": str(payload.get("ai_time") or ""),
        "ai_location": str(payload.get("ai_location") or ""),
        "ai_event": str(payload.get("ai_event") or ""),
        "objects": objects[:12],
        "label": str(payload.get("photo_id") or row["photo_id"] or row["id"]),
    }


def expand_graph(
    run_id: str,
    *,
    seed_node_id: int | None = None,
    seed_photo_id: int | None = None,
    edge_types: Sequence[str] | None = None,
    min_weight: float = 0.0,
    max_neighbors: int = 32,
    data_root: Path | None = None,
) -> dict[str, Any]:
    """Return seed + neighbor nodes and edges for selected types (incl. object_edge)."""
    path = _graph_path(run_id, data_root=data_root)
    if not path.exists():
        return {"run_id": run_id, "nodes": [], "edges": [], "seed_node_id": None, "exists": False}

    selected = _selected_edge_types(edge_types)
    conn = connect_graph_db(path)
    try:
        seed_row = None
        if seed_node_id is not None:
            seed_row = conn.execute(
                "SELECT id, photo_id, payload_json FROM nodes WHERE id=? AND type='memory'",
                (int(seed_node_id),),
            ).fetchone()
        elif seed_photo_id is not None:
            seed_row = conn.execute(
                "SELECT id, photo_id, payload_json FROM nodes WHERE photo_id=? AND type='memory' LIMIT 1",
                (int(seed_photo_id),),
            ).fetchone()
        else:
            seed_row = conn.execute(
                "SELECT id, photo_id, payload_json FROM nodes WHERE type='memory' ORDER BY id ASC LIMIT 1"
            ).fetchone()

        if seed_row is None:
            return {
                "run_id": run_id,
                "nodes": [],
                "edges": [],
                "seed_node_id": None,
                "exists": True,
            }

        seed_id = int(seed_row["id"])
        all_edges = _load_edges(conn, selected_types=selected, min_weight=min_weight)
        incident = [e for e in all_edges if e["source"] == seed_id or e["target"] == seed_id]
        incident.sort(key=lambda e: e["weight"], reverse=True)
        incident = incident[: max(1, int(max_neighbors))]

        neighbor_ids = {seed_id}
        for e in incident:
            neighbor_ids.add(int(e["source"]))
            neighbor_ids.add(int(e["target"]))

        placeholders = ",".join("?" * len(neighbor_ids))
        rows = conn.execute(
            f"SELECT id, photo_id, payload_json FROM nodes WHERE id IN ({placeholders})",
            tuple(neighbor_ids),
        ).fetchall()
        nodes = [_node_card(r, _parse_payload(r["payload_json"])) for r in rows]
        edge_stats = {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in EDGE_TABLES}
    finally:
        conn.close()

    return {
        "run_id": run_id,
        "seed_node_id": seed_id,
        "nodes": nodes,
        "edges": incident,
        "edge_stats": edge_stats,
        "edge_types": selected,
        "exists": True,
    }
