"""Automatic time segments for evolving mining: cut the EXIF timeline at locally large capture gaps."""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from datetime import datetime
from typing import Any

MIN_ADAPTIVE_GAPS = 30
FALLBACK_HOURS = 48.0
MIN_SEGMENT_PHOTOS = 3


def _env(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def split_points(gaps_hours: list[float]) -> tuple[list[int], str]:
    """Indices i where photos i and i+1 fall into different segments, plus the mode used."""
    if len(gaps_hours) < MIN_ADAPTIVE_GAPS:
        return [i for i, g in enumerate(gaps_hours) if g > FALLBACK_HOURS], "fallback"
    window = int(_env("EVOLVING_SEGMENT_WINDOW", 5))
    log_ratio = math.log(_env("EVOLVING_SEGMENT_RATIO", 10))
    min_hours = _env("EVOLVING_SEGMENT_MIN_HOURS", 6)
    max_hours = _env("EVOLVING_SEGMENT_MAX_HOURS", 168)
    logs = [math.log(max(g, 1e-3)) for g in gaps_hours]
    cuts = []
    for i, gap in enumerate(gaps_hours):
        neighbors = logs[max(0, i - window):i] + logs[i + 1:i + 1 + window]
        level = sum(neighbors) / len(neighbors)
        if gap > max_hours or (gap >= min_hours and logs[i] > level + log_ratio):
            cuts.append(i)
    return cuts, "adaptive"


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _span(start: datetime, end: datetime) -> str:
    if start.date() == end.date():
        return f"{start:%Y-%m-%d}"
    if start.year == end.year:
        return f"{start:%Y-%m-%d}～{end:%m-%d}"
    return f"{start:%Y-%m-%d}～{end:%Y-%m-%d}"


def auto_segments(graph_conn) -> dict[str, Any]:
    photos = []
    for row in graph_conn.execute("SELECT photo_id, payload_json FROM nodes WHERE type='memory'"):
        payload = json.loads(row["payload_json"])
        dt = _parse(str((payload.get("time") or {}).get("absolute") or ""))
        if dt is None:
            continue
        city = ((payload.get("location") or {}).get("admin") or {}).get("city") or ""
        photos.append((dt, int(row["photo_id"]), city))
    photos.sort()
    if not photos:
        return {"mode": "fallback", "segments": []}

    gaps = [(b[0] - a[0]).total_seconds() / 3600 for a, b in zip(photos, photos[1:])]
    cuts, mode = split_points(gaps)
    bounds = [0] + [i + 1 for i in cuts] + [len(photos)]
    segments, seen = [], Counter()
    for lo, hi in zip(bounds, bounds[1:]):
        group = photos[lo:hi]
        cities = Counter(city for _, _, city in group if city)
        top_city = cities.most_common(1)[0][0] if cities else "未知城市"
        name = f"{_span(group[0][0], group[-1][0])} {top_city}"
        seen[name] += 1
        if seen[name] > 1:
            name = f"{name}#{seen[name]}"
        segments.append({
            "name": name,
            "photo_ids": {pid for _, pid, _ in group},
            "start": group[0][0].isoformat(),
            "end": group[-1][0].isoformat(),
            "cities": [city for city, _ in cities.most_common()],
        })
    return {"mode": mode, "segments": segments}


def segment_report(graph_conn, *, min_photos: int = 5) -> dict[str, Any]:
    data = auto_segments(graph_conn)
    kept = [s for s in data["segments"] if len(s["photo_ids"]) >= MIN_SEGMENT_PHOTOS]
    return {
        "mode": data["mode"],
        "segment_count": len(kept),
        "comparable_count": sum(len(s["photo_ids"]) >= min_photos for s in kept),
    }
