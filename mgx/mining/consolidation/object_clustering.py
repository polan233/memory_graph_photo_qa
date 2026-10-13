"""Cluster VLM `objects` text units (replaces SAM visual clustering)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from mgx.graph.common import embed_texts, normalize_text
from mgx.mining.consolidation._cluster_utils import _cluster_by_similarity


def cluster_text_objects(graph_conn, *, threshold: float = 0.80) -> list[dict[str, Any]]:
    """
    One item per `context_text_units` object row (photo × object text), embedded by normalized text.
    Identical object names across photos always merge; near-synonyms merge above `threshold`.
    """
    rows = graph_conn.execute(
        "SELECT id, photo_id, text FROM context_text_units WHERE unit_type='object'"
    ).fetchall()
    if not rows:
        return []

    texts = list(dict.fromkeys(normalize_text(r["text"]) for r in rows if normalize_text(r["text"])))
    vectors = dict(zip(texts, embed_texts(texts)))

    items = []
    raw_text_by_unit: dict[int, str] = {}
    for row in rows:
        vec = vectors.get(normalize_text(row["text"]))
        if vec is None:
            continue
        emb = np.asarray(vec, dtype=np.float32)
        if np.linalg.norm(emb) <= 1e-8:
            continue
        raw_text_by_unit[row["id"]] = row["text"]
        items.append({
            "unit_id": row["id"], "source_id": str(row["id"]),
            "photo_id": row["photo_id"], "embedding": emb,
        })

    clusters = _cluster_by_similarity(items, threshold, prefix="object")
    for cluster in clusters:
        counts = Counter(raw_text_by_unit[u] for u in cluster["unit_ids"])
        cluster["canonical_label"] = counts.most_common(1)[0][0]
        cluster["variants"] = sorted(counts)
    return clusters
