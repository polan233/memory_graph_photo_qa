"""Greedy near-duplicate photo selection by visual embedding similarity."""

from __future__ import annotations

import numpy as np

PHOTO_DEDUP_THRESHOLD = 0.9


def deduplicate_embeddings(
    items: list[tuple[int, list[float] | None]],
    *,
    threshold: float = PHOTO_DEDUP_THRESHOLD,
) -> tuple[list[int], list[dict]]:
    kept_ids: list[int] = []
    kept_vectors: list[np.ndarray] = []
    duplicates: list[dict] = []
    for photo_id, raw in items:
        if raw is None or len(raw) == 0:
            kept_ids.append(photo_id)
            continue
        vector = np.asarray(raw, dtype=float)
        norm = np.linalg.norm(vector)
        if norm == 0:
            kept_ids.append(photo_id)
            continue
        vector = vector / norm
        if kept_vectors:
            similarities = np.stack(kept_vectors) @ vector
            best = int(np.argmax(similarities))
            similarity = float(similarities[best])
            if similarity >= threshold:
                duplicates.append(
                    {
                        "photo_id": photo_id,
                        "kept_photo_id": kept_ids[best],
                        "similarity": round(similarity, 6),
                    }
                )
                continue
        kept_ids.append(photo_id)
        kept_vectors.append(vector)
    return kept_ids, duplicates
