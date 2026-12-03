"""Tiny run directories for knowledge-rating tests."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from mgx.baseline.store import connect_baseline_db, insert_photo_info
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.db import connect_run_db, upsert_photo


def write_run(
    tmp_path: Path,
    *,
    patterns: list[dict],
    omnis: list[dict],
    photos: dict[int, str],
    persons: list[dict] | None = None,
    faces: list[dict] | None = None,
    run_id: str = "rknow1",
    jpeg_for: set[int] | None = None,
) -> str:
    base = tmp_path / "runs" / run_id
    base.mkdir(parents=True)
    (base / "run_manifest.json").write_text(
        json.dumps({"run_id": run_id, "photo_count": len(photos), "photos": []}),
        encoding="utf-8",
    )
    jpeg = base / "face.jpg"
    Image.new("RGB", (80, 80), (220, 30, 40)).save(jpeg)
    face_photos = jpeg_for if jpeg_for is not None else {face["photo_id"] for face in (faces or [])}

    graph = connect_graph_db(base / "graph.db")
    for photo_id in photos:
        graph.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', '{}')",
            (photo_id, photo_id),
        )
    for row in patterns:
        payload = {"source": row["source"], "summary": row["summary"]}
        graph.execute(
            "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at)"
            " VALUES (?, 'pattern', ?, ?, ?, 'now')",
            (row["id"], row["summary"][:12] or "标题", row["summary"], json.dumps(payload, ensure_ascii=False)),
        )
    for person in persons or []:
        graph.execute(
            "INSERT INTO consolidated_entities (id, entity_type, canonical_label, source_ids_json, created_at)"
            " VALUES (?, 'person', ?, ?, 'now')",
            (person["id"], person["label"], json.dumps(person["source_ids"])),
        )
    for face in faces or []:
        graph.execute(
            "INSERT INTO context_visual_units"
            " (id, node_id, photo_id, unit_type, source_id, bbox_json, created_at)"
            " VALUES (?, ?, ?, 'face', ?, ?, 'now')",
            (face["unit_id"], face["photo_id"], face["photo_id"], face["source_id"], json.dumps(face["bbox"])),
        )
    graph.commit()
    graph.close()

    baseline = connect_baseline_db(base / "baseline.db")
    run = connect_run_db(base / "run.db")
    for photo_id, exif_time in photos.items():
        insert_photo_info(baseline, {"photo_id": photo_id, "exif_time": exif_time, "caption": ""})
        jpeg_path = str(jpeg) if photo_id in face_photos else None
        upsert_photo(
            run,
            photo_id=photo_id,
            path=f"/photos/{run_id}/{photo_id}.jpg",
            jpeg_path=jpeg_path,
            exif_time=exif_time,
            address_full=None,
            address_nearest_poi=None,
            embedding_json=None,
        )
    for row in omnis:
        payload = {"stage": "window", "memory_ids": row["memory_ids"], "knowledge": row["summary"]}
        baseline.execute(
            "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at)"
            " VALUES (?, 'omniquery', ?, ?, ?, 'now')",
            (row["id"], row["summary"][:12] or "标题", row["summary"], json.dumps(payload, ensure_ascii=False)),
        )
    baseline.commit()
    baseline.close()
    run.commit()
    run.close()
    return run_id


def hours(count: int, *, start: int = 0) -> dict[int, str]:
    return {index: f"2024-01-01T{start + index - 1:02d}:00:00" for index in range(1, count + 1)}


def fill_patterns(counts: dict[str, int], *, mention: str | None = None) -> list[dict]:
    rows = []
    for source, count in counts.items():
        for index in range(1, count + 1):
            summary = f"{source}描述{index}"
            if mention and index == 1 and source == "stable":
                summary = mention
            rows.append({"id": f"{source}-{index}", "source": source, "summary": summary})
    return rows


def fill_omnis(count: int, *, photos: dict[int, str] | None = None) -> list[dict]:
    return [
        {"id": f"om-{index}", "summary": f"用户出门第{index}次", "memory_ids": [str(index)]}
        for index in range(1, count + 1)
    ]
