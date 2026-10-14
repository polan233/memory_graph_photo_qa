"""Photo → label lookups for mining: tags mapped to canonical names, and face-cluster person labels."""

from __future__ import annotations

import json
from collections import Counter


def canonical_names(graph_conn, kind: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    rows = graph_conn.execute(
        "SELECT canonical_label, extra_json FROM consolidated_entities WHERE entity_type='text_alias' AND entity_kind=?",
        (kind,),
    )
    for row in rows:
        for variant in json.loads(row["extra_json"] or "{}").get("variants", []):
            mapping[variant] = row["canonical_label"]
    return mapping


def _append(out: dict[int, list[str]], photo_id: int, label: str) -> None:
    labels = out.setdefault(int(photo_id), [])
    if label not in labels:
        labels.append(label)


def photo_tags(graph_conn, kind: str) -> dict[int, list[str]]:
    names = canonical_names(graph_conn, kind)
    out: dict[int, list[str]] = {}
    rows = graph_conn.execute(
        "SELECT photo_id, text FROM context_text_units WHERE unit_type='alias' AND alias_kind=? ORDER BY id",
        (kind,),
    )
    for row in rows:
        _append(out, row["photo_id"], names.get(row["text"], row["text"]))
    return out


def photo_persons(graph_conn) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    rows = graph_conn.execute(
        "SELECT id, canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person' ORDER BY id"
    ).fetchall()
    for row in rows:
        source_ids = json.loads(row["source_ids_json"] or "[]")
        if not source_ids:
            continue
        marks = ",".join("?" * len(source_ids))
        for face in graph_conn.execute(
            f"SELECT DISTINCT photo_id FROM context_visual_units WHERE source_id IN ({marks})", source_ids
        ):
            _append(out, face["photo_id"], row["canonical_label"] or row["id"])
    return out


def label_counts(by_photo: dict[int, list[str]]) -> Counter:
    return Counter(label for labels in by_photo.values() for label in labels)
