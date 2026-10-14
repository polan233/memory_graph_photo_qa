from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from mgx.mining.consolidation.face_clustering import cluster_faces
from mgx.mining.consolidation.object_clustering import cluster_text_objects
from mgx.mining.consolidation.text_alias_normalize import (
    find_alias_candidates_by_embedding,
    llm_confirm_alias_merges,
)
from mgx.mining.tagging import TAG_KINDS


def run_full_consolidation(
    graph_conn,
    *,
    face_threshold: float = 0.75,
    object_threshold: float = 0.80,
    text_threshold: float = 0.85,
) -> dict[str, int]:
    """
    Run all three consolidation steps (face / text objects / text alias) and write consolidated_entities.
    Returns stats: {face_clusters, object_clusters, text_alias_merges}.
    """
    now = datetime.now(timezone.utc).isoformat()
    face_count = object_count = text_count = 0
    graph_conn.execute("DELETE FROM consolidated_entities")

    # 1. Face clustering
    face_clusters = sorted(
        cluster_faces(graph_conn, threshold=face_threshold),
        key=lambda fc: (-len(fc["photo_ids"]), min(fc["unit_ids"])),
    )
    for index, fc in enumerate(face_clusters, start=1):
        graph_conn.execute(
            "INSERT OR REPLACE INTO consolidated_entities (id, entity_type, canonical_label, source_ids_json, extra_json, confidence, created_at) VALUES (?, 'person', ?, ?, ?, ?, ?)",
            (fc["cluster_id"], f"人物#{index}",
             json.dumps(fc["source_ids"], ensure_ascii=False),
             json.dumps({"unit_ids": fc["unit_ids"]}, ensure_ascii=False),
             fc.get("confidence", 0.0), now),
        )
        face_count += 1

    # 2. Text-object clustering (VLM `objects`)
    object_clusters = cluster_text_objects(graph_conn, threshold=object_threshold)
    for sc in object_clusters:
        graph_conn.execute(
            "INSERT OR REPLACE INTO consolidated_entities (id, entity_type, canonical_label, source_ids_json, extra_json, confidence, created_at) VALUES (?, 'object', ?, ?, ?, ?, ?)",
            (sc["cluster_id"], sc.get("canonical_label"),
             json.dumps(sc["source_ids"], ensure_ascii=False),
             json.dumps({"unit_ids": sc["unit_ids"], "photo_ids": sc["photo_ids"], "variants": sc["variants"]}, ensure_ascii=False),
             sc.get("confidence", 0.0), now),
        )
        object_count += 1

    # 3. Tag merge (for each tag kind)
    for kind in TAG_KINDS:
        candidates = find_alias_candidates_by_embedding(graph_conn, kind=kind, threshold=text_threshold)
        if candidates:
            alias_contexts = _build_alias_contexts(graph_conn, kind)
            merges = llm_confirm_alias_merges(candidates, kind=kind, alias_contexts=alias_contexts)
            for mg in merges:
                source_ids = _get_alias_unit_ids(graph_conn, kind, mg["variant_texts"])
                graph_conn.execute(
                    "INSERT OR REPLACE INTO consolidated_entities (id, entity_type, entity_kind, canonical_label, source_ids_json, extra_json, confidence, created_at) VALUES (?, 'text_alias', ?, ?, ?, ?, ?, ?)",
                    (f"alias_{kind}_{uuid.uuid4().hex[:8]}", kind, mg["canonical"],
                     json.dumps(source_ids, ensure_ascii=False),
                     json.dumps({"variants": mg["variant_texts"], "reason": mg["reason"]}, ensure_ascii=False),
                     0.9, now),
                )
                text_count += 1

    graph_conn.commit()
    return {"face_clusters": face_count, "object_clusters": object_count, "text_alias_merges": text_count}


def _build_alias_contexts(graph_conn, kind: str) -> dict[str, dict[str, Any]]:
    """Build per-alias context dict for LLM prompt enrichment."""
    rows = graph_conn.execute("""
        SELECT text, COUNT(DISTINCT photo_id) as photo_count
        FROM context_text_units
        WHERE unit_type='alias' AND alias_kind=?
        GROUP BY text
    """, (kind,)).fetchall()
    return {row["text"]: {"photo_count": row["photo_count"]} for row in rows}


def _get_alias_unit_ids(graph_conn, kind: str, texts: list[str]) -> list[int]:
    if not texts:
        return []
    placeholders = ",".join("?" * len(texts))
    rows = graph_conn.execute(
        f"SELECT id FROM context_text_units WHERE unit_type='alias' AND alias_kind=? AND text IN ({placeholders})",
        (kind, *texts),
    ).fetchall()
    return [row["id"] for row in rows]
