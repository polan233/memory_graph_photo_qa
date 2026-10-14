from datetime import datetime

_MISSING_TIME = 2**62
_FIELDS = (
    "memory_id", "time", "address_full", "fuzzy_time", "fuzzy_location",
    "caption", "note", "objects", "people", "environment", "activity",
    "all_text", "text_blocks",
)


def _time_key(text: str) -> int:
    raw = str(text or "").strip()
    if not raw:
        return _MISSING_TIME
    try:
        return int(datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return _MISSING_TIME


def info_to_memory(info: dict, *, photo_id: int, exif_time: str | None, address_full: str | None) -> dict:
    memory = {
        "memory_id": str(photo_id),
        "time": exif_time or "",
        "address_full": address_full or "",
        "fuzzy_time": info.get("fuzzy_time") or "",
        "fuzzy_location": info.get("fuzzy_location") or "",
        "caption": info.get("caption") or "",
        "note": "",
        "objects": info.get("objects") or [],
        "people": "",
        "environment": info.get("environment") or "",
        "activity": info.get("activity") or "",
        "all_text": info.get("all_text") or "",
        "text_blocks": info.get("text_blocks") or [],
    }
    return {key: memory[key] for key in _FIELDS}


def sort_memories(memories: list[dict]) -> list[dict]:
    return sorted(memories, key=lambda m: _time_key(str(m.get("time") or "")))
