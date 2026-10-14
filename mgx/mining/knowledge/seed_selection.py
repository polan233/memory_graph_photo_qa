from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from mgx.mining.labels import label_counts, photo_persons, photo_tags
from mgx.mining.tagging import TAG_KINDS

_TAG_REASON = {"time": "从照片推断的时间标签", "location": "从照片推断的地点标签", "event": "从照片推断的事件标签"}


def select_seeds(
    graph_conn,
    *,
    total_photos: int,
    min_seed_coverage: int = 1,
    max_seed_coverage_ratio: float = 0.6,
) -> list[dict[str, Any]]:
    """
    Select Tier 1 (mandatory personal meaning) and Tier 2 (statistical filter) seeds.
    Returns list of seed dicts with keys: id, tier, entity_type, entity_kind, entity_label, photo_count, reason.
    """
    seeds = []

    # ---- Tier 1: Mandatory personal meaning ----
    # Person consolidated entities
    person_rows = graph_conn.execute(
        "SELECT id, canonical_label FROM consolidated_entities WHERE entity_type='person'"
    ).fetchall()
    for row in person_rows:
        photo_count = _count_photos_for_person(graph_conn, row["id"])
        seeds.append({"id": row["id"], "tier": 1, "entity_type": "person",
                       "entity_kind": None, "entity_label": row["canonical_label"] or row["id"],
                       "photo_count": photo_count, "reason": "人脸聚类"})

    for kind in TAG_KINDS:
        for label, count in label_counts(photo_tags(graph_conn, kind)).items():
            if total_photos > 0 and count / total_photos > max_seed_coverage_ratio:
                continue
            seeds.append({"id": f"alias_{kind}_{label}", "tier": 1, "entity_type": "text_alias",
                          "entity_kind": kind, "entity_label": label,
                          "photo_count": count, "reason": _TAG_REASON[kind]})

    # ---- Tier 2: Statistical filter ----
    tier2_candidates = []

    # SAM objects
    obj_rows = graph_conn.execute(
        "SELECT id, canonical_label, extra_json FROM consolidated_entities WHERE entity_type='object'"
    ).fetchall()
    for row in obj_rows:
        extra = json.loads(row["extra_json"] or "{}")
        photo_count = len(extra.get("photo_ids", []))
        tier2_candidates.append({"id": row["id"], "tier": 2, "entity_type": "object",
                                  "entity_kind": None, "entity_label": row["canonical_label"] or row["id"],
                                  "photo_count": photo_count, "reason": ""})

    # Filter Tier 2
    for c in tier2_candidates:
        coverage = c["photo_count"] / total_photos if total_photos > 0 else 0
        if c["photo_count"] >= min_seed_coverage and coverage <= max_seed_coverage_ratio:
            c["reason"] = f"覆盖率 {coverage:.1%} 在允许范围内"
            seeds.append(c)

    # ---- Tier 2: Photo cluster seeds (graph connectivity) ----
    cluster_seeds = _select_photo_cluster_seeds(
        graph_conn, total_photos=total_photos,
        min_seed_coverage=min_seed_coverage,
        max_seed_coverage_ratio=max_seed_coverage_ratio,
    )
    seeds.extend(cluster_seeds)

    return seeds


def _count_photos_for_person(graph_conn, person_id: str) -> int:
    extra = graph_conn.execute(
        "SELECT extra_json FROM consolidated_entities WHERE id=?", (person_id,)
    ).fetchone()
    if extra and extra["extra_json"]:
        data = json.loads(extra["extra_json"])
        unit_ids = data.get("unit_ids", [])
        if unit_ids:
            placeholders = ",".join("?" * len(unit_ids))
            row = graph_conn.execute(
                f"SELECT COUNT(DISTINCT photo_id) FROM context_visual_units WHERE id IN ({placeholders})",
                unit_ids,
            ).fetchone()
            return row[0] if row else 0
    return 0


def _select_photo_cluster_seeds(
    graph_conn,
    *,
    total_photos: int,
    min_seed_coverage: int,
    max_seed_coverage_ratio: float,
    min_shared_kinds: int = 2,
) -> list[dict[str, Any]]:
    """Find tightly connected photo clusters via shared multi-kind entity associations.

    Photos sharing >= min_shared_kinds different entity kinds (time, location, person,
    event, object) are connected. Connected components become Tier 2 seeds.
    """
    # {entity_ref: {kind, photo_set}}
    entity_photos: dict[str, dict] = {}

    def _add(kind: str, ref: str, photo_id: int) -> None:
        if ref not in entity_photos:
            entity_photos[ref] = {"kind": kind, "photos": set()}
        entity_photos[ref]["photos"].add(photo_id)

    for kind in TAG_KINDS:
        for pid, labels in photo_tags(graph_conn, kind).items():
            for label in labels:
                _add(kind, f"{kind}:{label}", pid)
    for pid, labels in photo_persons(graph_conn).items():
        for label in labels:
            _add("person", f"person:{label}", pid)

    # SAM objects
    for row in graph_conn.execute(
        "SELECT id, extra_json FROM consolidated_entities WHERE entity_type='object'"
    ).fetchall():
        extra = json.loads(row["extra_json"] or "{}")
        for pid in extra.get("photo_ids", []):
            _add("object", f"obj:{row['id']}", pid)

    # Build pair → {kind, ...} for photos sharing entities
    pair_kinds: dict[tuple, set[str]] = defaultdict(set)
    for ref, data in entity_photos.items():
        if total_photos > 0 and len(data["photos"]) > max_seed_coverage_ratio * total_photos:
            continue
        kind = data["kind"]
        photos = sorted(data["photos"])
        for i in range(len(photos)):
            for j in range(i + 1, len(photos)):
                pair_kinds[(photos[i], photos[j])].add(kind)

    # Filter pairs with >= min_shared_kinds different entity kinds
    edges: list[tuple] = []
    all_photos: set[int] = set()
    for (p1, p2), kinds in pair_kinds.items():
        if len(kinds) >= min_shared_kinds:
            edges.append((p1, p2))
            all_photos.add(p1)
            all_photos.add(p2)

    if not edges:
        return []

    # Union-Find
    parent: dict[int, int] = {}
    def find(x: int) -> int:
        if x not in parent:
            parent[x] = x
        if parent[x] != x:
            parent[x] = find(parent[x])
        return parent[x]
    def union(x: int, y: int) -> None:
        px, py = find(x), find(y)
        if px != py:
            parent[px] = py

    for p1, p2 in edges:
        union(p1, p2)

    # Collect components
    components: dict[int, list[int]] = defaultdict(list)
    for p in all_photos:
        components[find(p)].append(p)

    # Create seeds
    seeds: list[dict[str, Any]] = []
    for root, comp in components.items():
        size = len(comp)
        if size < min_seed_coverage:
            continue
        if total_photos > 0 and size / total_photos > max_seed_coverage_ratio:
            continue
        seeds.append({
            "id": f"cluster_{root}",
            "tier": 2,
            "entity_type": "photo_cluster",
            "entity_kind": "photo_cluster",
            "entity_label": f"紧密关联照片群 ({size}张)",
            "photo_count": size,
            "photo_ids": comp,
            "reason": f"图连通性聚类，{size} 张照片共享 ≥{min_shared_kinds} 种语义关联",
        })

    return seeds
