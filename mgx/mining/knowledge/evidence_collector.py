from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, List, Sequence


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
        addr_data = payload.get("address") or payload.get("location") or {}
        node_map[r["photo_id"]] = {
            "exif_time": time_data.get("absolute"),
            "address": addr_data.get("full") or addr_data.get("district"),
            "environment": payload.get("environment") or "",
            "all_text": payload.get("all_text") or "",
        }

    # --- Load text units ---
    text_rows = graph_conn.execute(
        f"SELECT photo_id, unit_type, alias_kind, text FROM context_text_units WHERE photo_id IN ({placeholders})",
        selected_ids,
    ).fetchall()

    photo_data: dict[int, dict] = defaultdict(lambda: {"ai_caption": None, "aliases": defaultdict(list)})
    for r in text_rows:
        pid = r["photo_id"]
        ut = r["unit_type"]
        if ut == "ai_semantic" and r["alias_kind"] == "event":
            existing = photo_data[pid]["ai_caption"]
            photo_data[pid]["ai_caption"] = r["text"] if existing is None else f"{existing}; {r['text']}"
        elif ut == "alias":
            photo_data[pid]["aliases"][r["alias_kind"]].append(r["text"])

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
        pd = photo_data.get(pid, {})
        vd = visual_map.get(pid, {})
        aliases = {k: list(v) for k, v in pd.get("aliases", {}).items()}
        result.append({
            "photo_id": pid,
            "exif_time": nd.get("exif_time"),
            "address": nd.get("address"),
            "environment": nd.get("environment", ""),
            "all_text": nd.get("all_text", ""),
            "ai_caption": pd.get("ai_caption"),
            "aliases": aliases,
            "full_photo_url": vd.get("full_photo_url"),
            "face_urls": vd.get("face_urls", []),
            "sam_urls": vd.get("sam_urls", []),
        })
    return result
