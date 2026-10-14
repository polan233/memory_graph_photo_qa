from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, List, Sequence

from mgx.mining.labels import photo_persons, photo_tags
from mgx.mining.tagging import TAG_KINDS
from mgx.photo_io.admin_schema import admin_address_text


def collect_evidence(
    graph_conn,
    photo_ids: Sequence[int],
    *,
    max_full_photos: int = 6,
    core_source_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Collect per-photo evidence dicts for the given photo IDs.
    Each photo dict:
      {photo_id, exif_time, address, environment, all_text, ai_caption, aliases: {kind: [texts]},
       full_photo_url, face_urls: [str], sam_urls: [str]}

    Returns at most max_full_photos photos.
    If core_source_ids is provided, only face/sam slices with source_id in this set
    are included (others are noise for pattern mining).
    """
    if not photo_ids:
        return []

    selected_ids = list(photo_ids)[:max_full_photos]
    placeholders = ",".join("?" * len(selected_ids))

    # --- Load nodes (EXIF time, address) ---
    node_rows = graph_conn.execute(
        f"SELECT photo_id, payload_json FROM nodes WHERE photo_id IN ({placeholders}) AND type='memory'",
        selected_ids,
    ).fetchall()
    node_map: dict[int, dict] = {}
    for r in node_rows:
        payload = json.loads(r["payload_json"]) if isinstance(r["payload_json"], str) else (r["payload_json"] or {})
        time_data = payload.get("time", {})
        loc = payload.get("location") or {}
        node_map[r["photo_id"]] = {
            "exif_time": time_data.get("absolute"),
            "address": loc.get("full") or admin_address_text(loc.get("admin") or {}) or None,
            "environment": payload.get("environment") or "",
            "all_text": payload.get("all_text") or "",
        }

    # --- Load text units ---
    text_rows = graph_conn.execute(
        f"SELECT photo_id, text FROM context_text_units"
        f" WHERE photo_id IN ({placeholders}) AND unit_type='ai_semantic' AND alias_kind='event'",
        selected_ids,
    ).fetchall()
    captions: dict[int, str] = {}
    for r in text_rows:
        pid = r["photo_id"]
        captions[pid] = f"{captions[pid]}; {r['text']}" if pid in captions else r["text"]

    labels_by_kind = {kind: photo_tags(graph_conn, kind) for kind in TAG_KINDS}
    labels_by_kind["person"] = photo_persons(graph_conn)

    # --- Load visual units (full photo + face snippets + SAM crops) ---
    visual_rows = graph_conn.execute(
        f"SELECT photo_id, unit_type, image_url, source_id FROM context_visual_units "
        f"WHERE photo_id IN ({placeholders}) ORDER BY photo_id, unit_type",
        selected_ids,
    ).fetchall()

    visual_map: dict[int, dict] = defaultdict(lambda: {"full_photo_url": None, "face_urls": [], "sam_urls": []})
    for r in visual_rows:
        pid = r["photo_id"]
        url = r["image_url"] or ""
        sid = r["source_id"]
        if r["unit_type"] == "photo" and not visual_map[pid]["full_photo_url"]:
            visual_map[pid]["full_photo_url"] = url
        elif r["unit_type"] == "face" and url:
            if core_source_ids is None or sid in core_source_ids:
                visual_map[pid]["face_urls"].append(url)
        elif r["unit_type"] == "sam_slice" and url:
            if core_source_ids is None or sid in core_source_ids:
                visual_map[pid]["sam_urls"].append(url)

    # --- Assemble result ---
    result = []
    for pid in selected_ids:
        nd = node_map.get(pid, {})
        vd = visual_map.get(pid, {})
        aliases = {kind: by_photo[pid] for kind, by_photo in labels_by_kind.items() if by_photo.get(pid)}
        result.append({
            "photo_id": pid,
            "exif_time": nd.get("exif_time"),
            "address": nd.get("address"),
            "environment": nd.get("environment", ""),
            "all_text": nd.get("all_text", ""),
            "ai_caption": captions.get(pid),
            "aliases": aliases,
            "full_photo_url": vd.get("full_photo_url"),
            "face_urls": vd.get("face_urls", []),
            "sam_urls": vd.get("sam_urls", []),
        })
    return result
