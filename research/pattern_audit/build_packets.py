#!/usr/bin/env python3
"""Build photo evidence packets for pattern audit. Read-only."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

RUN = Path("/Users/polan/memory_graph_experiment/data/runs/9d3c14b7-0fc7-4a81-a559-9265d1df2a45")
OUT = Path("/Users/polan/memory_graph_experiment/research/pattern_audit/packets.json")


def load():
    graph = sqlite3.connect(RUN / "graph.db")
    graph.row_factory = sqlite3.Row
    run = sqlite3.connect(RUN / "run.db")
    run.row_factory = sqlite3.Row
    photos = []
    for node in graph.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'"):
        payload = json.loads(node["payload_json"])
        exif = run.execute(
            "SELECT exif_time, address_full, address_admin_json FROM photos WHERE id=?",
            (node["photo_id"],),
        ).fetchone()
        admin = json.loads(exif["address_admin_json"] or "{}") if exif else {}
        tag_path = RUN / "cache" / "tags" / f"{node['photo_id']}.json"
        tag = json.loads(tag_path.read_text()) if tag_path.is_file() else {}
        photos.append(
            {
                "photo_id": node["photo_id"],
                "path": payload.get("image_path"),
                "exif_time": (exif["exif_time"] if exif else None) or (payload.get("time") or {}).get("absolute"),
                "city": admin.get("city") or "",
                "province": admin.get("province") or "",
                "address": (exif["address_full"] if exif else None) or (payload.get("location") or {}).get("full") or "",
                "ai_time": payload.get("ai_time") or "",
                "ai_location": payload.get("ai_location") or "",
                "ai_event": payload.get("ai_event") or "",
                "tag_location": tag.get("location") or [],
                "tag_event": tag.get("event") or [],
            }
        )
    people = {}
    for row in graph.execute(
        "SELECT canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person'"
    ):
        unit_ids = [int(x) for x in json.loads(row["source_ids_json"])]
        if not unit_ids:
            people[row["canonical_label"]] = []
            continue
        marks = ",".join("?" * len(unit_ids))
        ids = graph.execute(
            f"SELECT DISTINCT photo_id FROM context_visual_units WHERE id IN ({marks})",
            unit_ids,
        ).fetchall()
        people[row["canonical_label"]] = [r[0] for r in ids]
    graph.close()
    run.close()
    return photos, people


def brief(photo: dict) -> dict:
    return {
        "photo_id": photo["photo_id"],
        "path": photo["path"],
        "exif_time": photo["exif_time"],
        "city": photo["city"],
        "address": photo["address"],
        "ai_time": photo["ai_time"],
        "ai_location": photo["ai_location"],
        "ai_event": photo["ai_event"][:180],
        "tag_event": photo["tag_event"],
    }


def hour_bucket(exif_time: str | None) -> str:
    if not exif_time or "T" not in exif_time:
        return ""
    hour = int(exif_time.split("T", 1)[1][:2])
    if hour < 6:
        return "凌晨"
    if hour < 12:
        return "上午"
    if hour < 18:
        return "下午"
    return "晚上"


def season(exif_time: str | None) -> str:
    if not exif_time:
        return ""
    month = int(exif_time[5:7])
    return {1: "冬", 2: "冬", 3: "春", 4: "春", 5: "春", 6: "夏", 7: "夏", 8: "夏", 9: "秋", 10: "秋", 11: "秋", 12: "冬"}[month]


def stable_packet(kj: dict, photos: list[dict]) -> dict:
    cities: dict[str, int] = {}
    hours: dict[str, int] = {}
    for photo in photos:
        city = photo["city"] or "无城市"
        cities[city] = cities.get(city, 0) + 1
        bucket = hour_bucket(photo["exif_time"]) or "无时间"
        hours[bucket] = hours.get(bucket, 0) + 1
    samples = []
    for city, _ in sorted(cities.items(), key=lambda item: -item[1])[:2]:
        hits = [p for p in photos if p["city"] == city or (city and city in p["city"])]
        samples.extend(brief(p) for p in hits[:3])
    return {
        "recount_city": sorted(cities.items(), key=lambda item: -item[1])[:6],
        "recount_hour": sorted(hours.items(), key=lambda item: -item[1]),
        "photos": samples[:8],
    }


def contextual_packet(kj: dict, photos: list[dict], people: dict[str, list[int]]) -> dict:
    by_id = {p["photo_id"]: p for p in photos}
    label = kj.get("condition_value") or ""
    person = re.search(r"人物#\d+", label) or re.search(r"人物#\d+", kj.get("title") or "")
    if person and person.group(0) in people:
        chosen = [by_id[i] for i in people[person.group(0)] if i in by_id]
        return {"linked_person": person.group(0), "linked_count": len(chosen), "photos": [brief(p) for p in chosen[:12]]}
    words = [w for w in re.split(r"[且和与、，,\s]+", kj.get("condition_value") or "") if len(w) >= 2]
    scored = []
    for photo in photos:
        blob = " ".join(
            [
                photo["ai_time"],
                photo["ai_location"],
                photo["ai_event"],
                " ".join(photo["tag_location"]),
                " ".join(photo["tag_event"]),
                season(photo["exif_time"]),
            ]
        )
        score = sum(1 for word in words if word[:2] in blob or word in blob)
        if score:
            scored.append((score, photo))
    scored.sort(key=lambda item: -item[0])
    return {"match_words": words, "photos": [brief(p) for _, p in scored[:8]]}


def evolving_packet(kj: dict, photos: list[dict]) -> dict:
    segments = kj.get("source_segments") or []
    groups = []
    for segment in segments:
        match = re.search(r"(\d{4}-\d{2}-\d{2})", segment)
        city = "昆明" if "昆明" in segment else "上海" if "上海" in segment else ""
        day = match.group(1) if match else ""
        chosen = [
            p
            for p in photos
            if (not day or (p["exif_time"] or "").startswith(day)) and (not city or city in (p["city"] + p["province"] + p["address"]))
        ]
        groups.append({"segment": segment, "count": len(chosen), "photos": [brief(p) for p in chosen[:6]]})
    return {"groups": groups}


def main() -> None:
    photos, people = load()
    graph = sqlite3.connect(RUN / "graph.db")
    graph.row_factory = sqlite3.Row
    packets = []
    for row in graph.execute(
        "SELECT id, title, summary, knowledge_json FROM akb_knowledge WHERE knowledge_type='pattern' ORDER BY id"
    ):
        kj = json.loads(row["knowledge_json"])
        source = kj.get("source")
        if source == "stable":
            evidence = stable_packet(kj, photos)
        elif source == "evolving":
            evidence = evolving_packet(kj, photos)
        else:
            evidence = contextual_packet(kj, photos, people)
        packets.append(
            {
                "id": row["id"],
                "source": source,
                "title": row["title"],
                "summary": row["summary"],
                "knowledge": {k: kj[k] for k in kj if k not in {"title", "summary"}},
                "evidence": evidence,
            }
        )
    OUT.write_text(json.dumps(packets, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"packets={len(packets)} people={len(people)} photos={len(photos)} -> {OUT}")


if __name__ == "__main__":
    main()
