from __future__ import annotations

import json
from collections import defaultdict
from typing import Any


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
                       "photo_count": photo_count, "reason": "用户 narration 中命名过的人物"})

    # Time alias text units
    time_rows = graph_conn.execute(
        "SELECT DISTINCT text FROM context_text_units WHERE unit_type='alias' AND alias_kind='time'"
    ).fetchall()
    for row in time_rows:
        photo_count = _count_photos_for_alias_text(graph_conn, "time", row["text"])
        seeds.append({"id": f"time_alias_{row['text']}", "tier": 1, "entity_type": "text_alias",
                       "entity_kind": "time", "entity_label": row["text"],
                       "photo_count": photo_count, "reason": "用户的时间语义标签"})

    # Location alias text units
    loc_rows = graph_conn.execute(
        "SELECT DISTINCT text FROM context_text_units WHERE unit_type='alias' AND alias_kind='location'"
    ).fetchall()
    for row in loc_rows:
        photo_count = _count_photos_for_alias_text(graph_conn, "location", row["text"])
        seeds.append({"id": f"loc_alias_{row['text']}", "tier": 1, "entity_type": "text_alias",
                       "entity_kind": "location", "entity_label": row["text"],
                       "photo_count": photo_count, "reason": "用户的地点语义标签"})

    # Person alias text units
    person_alias_rows = graph_conn.execute(
        "SELECT DISTINCT text FROM context_text_units WHERE unit_type='alias' AND alias_kind='person'"
    ).fetchall()
    for row in person_alias_rows:
        photo_count = _count_photos_for_alias_text(graph_conn, "person", row["text"])
        seeds.append({"id": f"person_alias_{row['text']}", "tier": 1, "entity_type": "text_alias",
                       "entity_kind": "person", "entity_label": row["text"],
                       "photo_count": photo_count, "reason": "用户的人物语义标签"})

    # this_photo_memory units
    mem_rows = graph_conn.execute(
        "SELECT id, text, photo_id FROM context_text_units WHERE unit_type='this_photo_memory'"
    ).fetchall()
    for row in mem_rows:
        seeds.append({"id": f"mem_{row['id']}", "tier": 1, "entity_type": "this_photo_memory",
                       "entity_kind": None, "entity_label": row["text"][:50],
                       "photo_count": 1, "reason": "用户对单张照片的个人意义"})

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

    # AI events
    ai_rows = graph_conn.execute(
        "SELECT DISTINCT text, COUNT(DISTINCT photo_id) as cnt FROM context_text_units WHERE unit_type='ai_semantic' AND alias_kind='event' GROUP BY text"
    ).fetchall()
    for row in ai_rows:
        import hashlib
        tier2_candidates.append({"id": f"ai_event_{hashlib.md5(row['text'].encode()).hexdigest()[:12]}", "tier": 2, "entity_type": "ai_event",
                                  "entity_kind": None, "entity_label": row["text"],
                                  "photo_count": row["cnt"], "reason": ""})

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


def _count_photos_for_alias_text(graph_conn, kind: str, text: str) -> int:
    row = graph_conn.execute(
        "SELECT COUNT(DISTINCT photo_id) FROM context_text_units WHERE unit_type='alias' AND alias_kind=? AND text=?",
        (kind, text),
    ).fetchone()
    return row[0] if row else 0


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
    import hashlib

    # {entity_ref: {kind, photo_set}}
    entity_photos: dict[str, dict] = {}

    def _add(kind: str, ref: str, photo_id: int) -> None:
        if ref not in entity_photos:
            entity_photos[ref] = {"kind": kind, "photos": set()}
        entity_photos[ref]["photos"].add(photo_id)

    # Time aliases
    for row in graph_conn.execute(
        "SELECT DISTINCT photo_id, text FROM context_text_units WHERE unit_type='alias' AND alias_kind='time'"
    ).fetchall():
        _add("time", f"time:{row['text']}", row["photo_id"])

    # Location aliases
    for row in graph_conn.execute(
        "SELECT DISTINCT photo_id, text FROM context_text_units WHERE unit_type='alias' AND alias_kind='location'"
    ).fetchall():
        _add("location", f"loc:{row['text']}", row["photo_id"])

    # Person aliases
    for row in graph_conn.execute(
        "SELECT DISTINCT photo_id, text FROM context_text_units WHERE unit_type='alias' AND alias_kind='person'"
    ).fetchall():
        _add("person", f"person:{row['text']}", row["photo_id"])

    # AI events
    for row in graph_conn.execute(
        "SELECT DISTINCT text, photo_id FROM context_text_units WHERE unit_type='ai_semantic' AND alias_kind='event'"
    ).fetchall():
        _add("event", f"event:{hashlib.md5(row['text'].encode()).hexdigest()[:12]}", row["photo_id"])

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
