from __future__ import annotations

import json
from typing import Any, Dict, Set, Tuple

from mgx.mining.labels import photo_tags
from mgx.mining.tagging import TAG_KINDS


def build_photo_entity_index(graph_conn) -> Tuple[Dict[int, Set[str]], Dict[str, Dict[str, Any]]]:
    """
    Build two indices:
    - photo_index: photo_id → set of entity IDs
    - entity_index: entity_id → {entity_label, entity_kind, photo_set}
    Uses canonical tags for time/location/event and consolidated_entities for person/object.
    """
    photo_index: Dict[int, Set[str]] = {}
    entity_index: Dict[str, Dict[str, Any]] = {}

    def _register(entity_id: str, label: str, kind: str | None, photo_id: int) -> None:
        if photo_id not in photo_index:
            photo_index[photo_id] = set()
        photo_index[photo_id].add(entity_id)

        if entity_id not in entity_index:
            entity_index[entity_id] = {"entity_label": label, "entity_kind": kind, "photo_set": set()}
        entity_index[entity_id]["photo_set"].add(photo_id)

    for kind in TAG_KINDS:
        for pid, labels in photo_tags(graph_conn, kind).items():
            for label in labels:
                _register(f"alias_{kind}_{label}", label, kind, pid)

    # Person consolidated entities (need source_ids to find photos)
    person_rows = graph_conn.execute(
        "SELECT id, canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person'"
    ).fetchall()
    for row in person_rows:
        source_ids = json.loads(row["source_ids_json"] or "[]")
        if source_ids:
            placeholders = ",".join("?" * len(source_ids))
            face_photos = graph_conn.execute(
                f"SELECT DISTINCT photo_id FROM context_visual_units WHERE source_id IN ({placeholders})",
                source_ids,
            ).fetchall()
            for fp in face_photos:
                _register(row["id"], row["canonical_label"] or row["id"], "person", fp["photo_id"])

    # SAM objects
    obj_rows = graph_conn.execute(
        "SELECT id, canonical_label, extra_json FROM consolidated_entities WHERE entity_type='object'"
    ).fetchall()
    for row in obj_rows:
        extra = json.loads(row["extra_json"] or "{}")
        for pid in extra.get("photo_ids", []):
            _register(row["id"], row["canonical_label"] or row["id"], "object", pid)

    return photo_index, entity_index


def expand_seed(
    seed: dict[str, Any],
    entity_index: Dict[str, Dict[str, Any]],
    photo_index: Dict[int, Set[str]],
    *,
    total_photos: int,
    lift_threshold: float = 1.5,
    max_coverage: float = 0.6,
    min_seed_photos: int = 2,
) -> list[dict[str, Any]]:
    """
    For a given seed entity, find all other entities with significant Lift.
    Returns list of expanded entity dicts with lift value.
    """
    seed_id = seed["id"]
    photo_ids = seed.get("photo_ids")

    if photo_ids:
        P_S = set(photo_ids)
    elif seed_id in entity_index:
        P_S = entity_index[seed_id]["photo_set"]
    else:
        return []
    if len(P_S) < min_seed_photos:
        return []

    expansion = []
    for eid, edata in entity_index.items():
        if eid == seed_id:
            continue

        P_E = edata["photo_set"]
        if len(P_E) / total_photos > max_coverage:
            continue  # skip overly generic entities

        shared = len(P_S & P_E)
        if shared == 0:
            continue

        P_E_given_S = shared / len(P_S)
        P_E_global = len(P_E) / total_photos
        if P_E_global == 0:
            continue
        lift = P_E_given_S / P_E_global

        if lift > lift_threshold:
            expansion.append({
                "entity_id": eid,
                "entity_label": edata["entity_label"],
                "entity_kind": edata.get("entity_kind"),
                "lift": round(lift, 2),
                "shared_photos": shared,
            })

    expansion.sort(key=lambda x: x["lift"], reverse=True)
    return expansion
