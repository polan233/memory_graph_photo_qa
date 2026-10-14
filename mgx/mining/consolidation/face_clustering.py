from __future__ import annotations

import json
import uuid
from collections import defaultdict
from typing import Any, Dict, List

import numpy as np

from mgx.mining.consolidation._cluster_utils import _cluster_by_similarity


def cluster_faces(
    graph_conn,
    *,
    threshold: float = 0.75,
    model: str = "stored",
) -> list[dict[str, Any]]:
    """
    Cluster face visual units by embedding similarity.
    Uses numpy batch cosine similarity + Union-Find for efficient
    O(N²*D) one-shot clustering instead of O(N³) pairwise agglomerative.

    Returns list of {cluster_id, source_ids[], unit_ids[], photo_ids[], canonical_label, confidence}.
    """
    rows = graph_conn.execute("""
        SELECT cvu.id, cvu.photo_id, cvu.source_id, cve.embedding_json
        FROM context_visual_units cvu
        JOIN context_visual_embeddings cve ON cve.visual_unit_id = cvu.id
        WHERE cvu.unit_type = 'face' AND cve.model = ?
    """, (model,)).fetchall()

    if not rows:
        return []

    items = []
    for row in rows:
        emb = json.loads(row["embedding_json"]) if isinstance(row["embedding_json"], str) else row["embedding_json"]
        emb_vec = np.asarray(emb, dtype=np.float32)
        if np.linalg.norm(emb_vec) <= 1e-8:  # skip degenerate embeddings
            continue
        items.append({
            "unit_id": row["id"], "source_id": row["source_id"],
            "embedding": emb_vec, "photo_id": row["photo_id"],
        })

    return _cluster_by_similarity(items, threshold, prefix="person")
