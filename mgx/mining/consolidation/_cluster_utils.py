from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any, List

import numpy as np


def _cluster_by_similarity(
    items: list[dict[str, Any]],
    threshold: float,
    *,
    prefix: str = "cluster",
) -> list[dict[str, Any]]:
    """
    One-shot clustering via numpy batch cosine similarity + Union-Find.

    Steps:
    1. Stack N embeddings → (N, D) matrix, L2-normalize
    2. Compute N×N cosine similarity: sim = E @ E.T
    3. Find all pairs above threshold → Union-Find merge
    4. For each component with ≥2 items, build cluster dict

    Complexity: O(N²·D) with numpy C-level operations, equivalent to
    ~1 single-pass similarity computation instead of O(N³) agglomerative.
    """
    N = len(items)
    if N < 2:
        return []

    emb_mat = np.stack([it["embedding"] for it in items]).astype(np.float32)

    # L2 normalize (skip zero-norm rows)
    norms = np.linalg.norm(emb_mat, axis=1, keepdims=True)
    safe_norms = np.where(norms < 1e-8, 1.0, norms)
    emb_mat = emb_mat / safe_norms

    # All-pairs cosine similarity
    sim = emb_mat @ emb_mat.T

    # Union-Find
    parent = np.arange(N, dtype=np.int32)

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(x: int, y: int) -> None:
        px, py = _find(x), _find(y)
        if px != py:
            parent[px] = py

    # Find pairs above threshold (upper triangle only)
    ri, ci = np.where(sim > threshold)
    for i, j in zip(ri, ci):
        if i < j:
            _union(int(i), int(j))

    # Group by component
    comps: dict[int, list[int]] = defaultdict(list)
    for i in range(N):
        comps[_find(i)].append(i)

    # Build result
    result = []
    for indices in comps.values():
        if len(indices) < 2:
            continue

        source_ids = [items[i]["source_id"] for i in indices]
        unit_ids = [items[i]["unit_id"] for i in indices]
        photo_ids = sorted({
            items[i]["photo_id"] for i in indices
            if items[i].get("photo_id") is not None
        })

        # Confidence = max intra-cluster cosine similarity
        sub_sim = sim[np.ix_(indices, indices)]
        intra_sim = float(np.max(np.triu(sub_sim, k=1))) if len(indices) > 1 else 0.0

        result.append({
            "cluster_id": f"{prefix}_{uuid.uuid4().hex[:8]}",
            "source_ids": source_ids,
            "unit_ids": unit_ids,
            "photo_ids": photo_ids,
            "canonical_label": None,
            "confidence": round(intra_sim, 4),
        })

    return result
