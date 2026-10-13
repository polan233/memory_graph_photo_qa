"""Build the per-run explorer graph (graph.db) from run.db and VLM cache."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.graph.common import compose_ai_event, parse_ymd
from mgx.graph.context_units import refresh_context_text_units_for_nodes
from mgx.graph.edge_builders import build_edges, edge_count, table_edge_count
from mgx.graph.schema import EDGE_TABLES, ExplorerNode, connect_graph_db
from mgx.photo_io.db import connect_run_db
from mgx.photo_io.manifest import run_dir

# Vectors are used for edge building only and never persisted in node payloads.
_EMBEDDING_KEYS = ("embedding", "photo_embedding")


def _vlm_cache_dir(run_id: str, data_root: Path) -> Path:
    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else run_dir(run_id, data_root=data_root)
    return base / "cache" / "vlm"


def _load_json_list(raw: str | None) -> list:
    return json.loads(raw) if raw else []


def _load_vlm(vlm_dir: Path, photo_id: int) -> Dict[str, Any]:
    path = vlm_dir / f"{photo_id}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _face_payload(row) -> Dict[str, Any]:
    x1, y1, x2, y2 = json.loads(row["bbox_json"])
    return {
        "face_id": str(row["id"]),
        "bbox": {"x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1},
        "embedding": _load_json_list(row["embedding_json"]),
    }


def _strip_embeddings(payload: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in payload.items() if k not in _EMBEDDING_KEYS}
    out["people"] = {
        "faces": [{k: v for k, v in f.items() if k not in _EMBEDDING_KEYS} for f in payload["people"]["faces"]]
    }
    return out


def build_graph_for_run(run_id: str, *, data_root: Path | None = None) -> Dict[str, Any]:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    base = run_dir(run_id, data_root=root)
    graph_path = base / "graph.db"
    graph_path.unlink(missing_ok=True)
    vlm_dir = _vlm_cache_dir(run_id, root)

    run_conn = connect_run_db(base / "run.db")
    photos = run_conn.execute("SELECT * FROM photos ORDER BY id").fetchall()
    faces_by_photo: Dict[int, List[Dict[str, Any]]] = {}
    for row in run_conn.execute("SELECT * FROM faces ORDER BY id"):
        faces_by_photo.setdefault(int(row["photo_id"]), []).append(_face_payload(row))
    run_conn.close()
    if not photos:
        raise RuntimeError(f"run {run_id} has no photos to build a graph from")

    graph = connect_graph_db(graph_path)
    nodes: List[ExplorerNode] = []
    for row in photos:
        photo_id = int(row["id"])
        sem = _load_vlm(vlm_dir, photo_id)
        year, month, day = parse_ymd(row["exif_time"])
        admin = {}
        raw_admin = row["address_admin_json"] if "address_admin_json" in row.keys() else None
        if raw_admin:
            try:
                parsed = json.loads(raw_admin)
                if isinstance(parsed, dict):
                    admin = parsed
            except (TypeError, json.JSONDecodeError):
                admin = {}
        location = {
            "full": row["address_full"] or "",
            "nearest_poi": row["address_nearest_poi"] or "",
            "admin": admin,
        }
        if "gps_lat" in row.keys() and row["gps_lat"]:
            location["gps_lat"] = row["gps_lat"]
        if "gps_lon" in row.keys() and row["gps_lon"]:
            location["gps_lon"] = row["gps_lon"]
        payload = {
            "photo_id": photo_id,
            "image_path": row["jpeg_path"] or row["path"],
            "photo_embedding": _load_json_list(row["embedding_json"]),
            "time": {"absolute": row["exif_time"] or "", "year": year, "month": month, "day": day},
            "location": location,
            "people": {"faces": faces_by_photo.get(photo_id, [])},
            "ai_time": sem.get("fuzzy_time", ""),
            "ai_location": sem.get("fuzzy_location", ""),
            "ai_event": compose_ai_event(sem.get("caption"), sem.get("activity")),
            "objects": sem.get("objects", []),
        }
        cur = graph.execute(
            "INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
            (photo_id, json.dumps(_strip_embeddings(payload), ensure_ascii=False)),
        )
        nodes.append(ExplorerNode(node_id=int(cur.lastrowid), photo_id=photo_id, payload=payload))

    build_edges(graph, nodes)
    refresh_context_text_units_for_nodes(graph, nodes)
    graph.commit()
    result = {
        "run_id": run_id,
        "db_path": str(graph_path),
        "node_count": len(nodes),
        "edge_count": edge_count(graph),
        **{f"{name}_count": table_edge_count(graph, name) for name in EDGE_TABLES},
    }
    graph.close()
    return result
