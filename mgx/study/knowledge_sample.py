"""Sample pattern and omniquery sentences for one participant.

Reads graph.db and baseline.db together. That is allowed here because this
module is the study platform, not question answering. AGENTS rule 5 only
constrains the two retrieval paths.
"""

from __future__ import annotations

import json
import random
import sqlite3
from datetime import datetime
from pathlib import Path

from mgx.photo_io.manifest import run_dir
from mgx.study import store
from mgx.study.knowledge_text import mention_numbers, render_text

PATTERN_SOURCES = ("stable", "contextual", "evolving")
PATTERN_QUOTA = 4
SAMPLE_EACH = 12


def parse_exif_time(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1]
    if len(text) > 4 and text[4] == ":":
        fmt = "%Y:%m:%d %H:%M:%S"
    elif "." in text:
        fmt = "%Y-%m-%dT%H:%M:%S.%f"
    else:
        fmt = "%Y-%m-%dT%H:%M:%S"
    try:
        return datetime.strptime(text, fmt)
    except ValueError:
        return None


def median_datetime(stamps: list[datetime]) -> datetime:
    ordered = sorted(stamps)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return ordered[mid - 1] + (ordered[mid] - ordered[mid - 1]) / 2


def iso_time(value: datetime) -> str:
    if value.microsecond:
        return value.isoformat(timespec="milliseconds")
    return value.isoformat(timespec="seconds")


def representative_faces(units: list[dict], limit: int = 4) -> list[dict]:
    best: dict[int, tuple[float, dict]] = {}
    for unit in units:
        bbox = unit["bbox"]
        area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
        if area <= 0:
            continue
        prev = best.get(unit["photo_id"])
        if prev is None or area > prev[0] or (area == prev[0] and unit["unit_id"] < prev[1]["unit_id"]):
            best[unit["photo_id"]] = (area, unit)
    ranked = sorted(best.values(), key=lambda item: (-item[0], item[1]["photo_id"], item[1]["unit_id"]))
    return [item[1] for item in ranked[:limit]]


def cited_knowledge_ids(data_root: Path, participant_id: str, run_id: str) -> list[str]:
    found: set[str] = set()
    for session_id in store.list_session_ids(data_root):
        events = store.read_events(session_id, data_root=data_root)
        created = next((event for event in events if event.get("type") == "session_created"), None)
        if created is None:
            continue
        if created.get("participant_id") != participant_id or created.get("run_id") != run_id:
            continue
        for event in events:
            if event.get("type") != "answer_shown":
                continue
            methods = event.get("methods")
            if not isinstance(methods, dict):
                continue
            for panel in methods.values():
                if not isinstance(panel, dict):
                    continue
                for knowledge_id in panel.get("cited_knowledge_ids") or []:
                    found.add(str(knowledge_id))
    return sorted(found)


def sample_knowledge(
    run_id: str,
    *,
    participant_id: str,
    seed: int,
    data_root: Path,
    excluded_ids: list[str] | None = None,
) -> dict:
    root = Path(data_root).expanduser().resolve()
    base = run_dir(run_id, data_root=root)
    if excluded_ids is None:
        excluded = cited_knowledge_ids(root, participant_id, run_id)
    else:
        excluded = sorted({str(item) for item in excluded_ids})
    blocked = set(excluded)
    rng = random.Random(seed)
    graph = _ro(base / "graph.db")
    baseline = _ro(base / "baseline.db")
    try:
        patterns = _load_patterns(graph, blocked)
        timed, untimed = _load_omni(baseline, blocked)
        selected_patterns = _select_patterns(patterns, rng)
        selected_omni, bounds = _select_omni(timed, untimed, rng)
        persons = _persons(graph, base / "run.db", selected_patterns)
    finally:
        graph.close()
        baseline.close()
    chosen = _shuffled(rng, selected_patterns + selected_omni)
    items = []
    for order, row in enumerate(chosen, start=1):
        original = row["original_text"]
        items.append({
            "knowledge_id": row["knowledge_id"],
            "source": row["source"],
            "subtype": row["subtype"],
            "time_quartile": row["time_quartile"],
            "median_time": None if row["median_time"] is None else iso_time(row["median_time"]),
            "original_text": original,
            "display_text": render_text(original, {}),
            "order": order,
        })
    return {
        "sampler": "v2",
        "omniquery_without_time": len(untimed),
        "pattern": _pattern_report(patterns, selected_patterns),
        "quartile_bounds": bounds,
        "items": items,
        "persons": persons,
        "excluded_knowledge_ids": excluded,
    }


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _shuffled(rng: random.Random, rows: list[dict]) -> list[dict]:
    copied = sorted(rows, key=lambda row: row["knowledge_id"])
    rng.shuffle(copied)
    return copied


def _load_patterns(conn: sqlite3.Connection, blocked: set[str]) -> list[dict]:
    rows = []
    for record in conn.execute(
        "SELECT id, summary, knowledge_json FROM akb_knowledge WHERE knowledge_type='pattern'"
    ):
        summary = record["summary"] or ""
        if not summary.strip() or str(record["id"]) in blocked:
            continue
        payload = json.loads(record["knowledge_json"])
        source = payload.get("source") if isinstance(payload, dict) else None
        if isinstance(source, str) and source in PATTERN_SOURCES:
            group = source
            subtype = source
        else:
            group = source if isinstance(source, str) else ""
            subtype = source if isinstance(source, str) and source else None
        rows.append({
            "knowledge_id": str(record["id"]),
            "source": "pattern",
            "subtype": subtype,
            "group": group,
            "original_text": summary,
            "time_quartile": None,
            "median_time": None,
        })
    return rows


def _omni_row(knowledge_id: str, summary: str, *, quartile, median) -> dict:
    return {
        "knowledge_id": knowledge_id,
        "source": "omniquery",
        "subtype": None,
        "original_text": summary,
        "time_quartile": quartile,
        "median_time": median,
    }


def _load_omni(conn: sqlite3.Connection, blocked: set[str]) -> tuple[list[dict], list[dict]]:
    times = _photo_times(conn)
    timed = []
    untimed = []
    for record in conn.execute(
        "SELECT id, summary, knowledge_json FROM akb_knowledge WHERE knowledge_type='omniquery'"
    ):
        summary = record["summary"] or ""
        if not summary.strip() or str(record["id"]) in blocked:
            continue
        payload = json.loads(record["knowledge_json"])
        memory_ids = payload.get("memory_ids") if isinstance(payload, dict) else None
        stamps = _stamps(memory_ids, times)
        row_id = str(record["id"])
        if not stamps:
            untimed.append(_omni_row(row_id, summary, quartile="none", median=None))
            continue
        timed.append(_omni_row(row_id, summary, quartile=None, median=median_datetime(stamps)))
    return timed, untimed


def _photo_times(conn: sqlite3.Connection) -> dict[int, datetime]:
    times = {}
    for record in conn.execute("SELECT photo_id, exif_time FROM photo_info"):
        parsed = parse_exif_time(record["exif_time"])
        if parsed is not None:
            times[int(record["photo_id"])] = parsed
    return times


def _photo_id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _stamps(memory_ids, times: dict[int, datetime]) -> list[datetime]:
    if not isinstance(memory_ids, list):
        return []
    stamps = []
    seen: set[int] = set()
    for memory_id in memory_ids:
        photo_id = _photo_id(memory_id)
        if photo_id is None or photo_id in seen:
            continue
        seen.add(photo_id)
        stamp = times.get(photo_id)
        if stamp is not None:
            stamps.append(stamp)
    return stamps


def _select_patterns(rows: list[dict], rng: random.Random) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row["group"], []).append(row)
    selected: list[dict] = []
    remainder: list[dict] = []
    for source in PATTERN_SOURCES:
        shuffled = _shuffled(rng, groups.get(source, []))
        selected.extend(shuffled[:PATTERN_QUOTA])
        remainder.extend(shuffled[PATTERN_QUOTA:])
    for source in sorted(key for key in groups if key not in PATTERN_SOURCES):
        remainder.extend(_shuffled(rng, groups[source]))
    if len(selected) < SAMPLE_EACH:
        selected.extend(remainder[: SAMPLE_EACH - len(selected)])
    if len(selected) < SAMPLE_EACH:
        raise ValueError("pattern 知识不足 12 条")
    return selected


def largest_remainder_quotas(sizes: list[int], seats: int) -> list[int]:
    """Hamilton apportionment. Equal remainders go to the earlier layer."""
    total = sum(sizes)
    if seats <= 0 or total <= 0:
        return [0] * len(sizes)
    quotas = []
    remainders = []
    for size in sizes:
        product = seats * size
        quotas.append(product // total)
        remainders.append(product % total)
    left = seats - sum(quotas)
    order = sorted(range(len(sizes)), key=lambda index: (-remainders[index], index))
    for index in order[:left]:
        quotas[index] += 1
    return quotas


def spill_excess_quotas(sizes: list[int], quotas: list[int]) -> list[int]:
    """Cap each layer at its size and give the spare seats to layers that still have room."""
    result = list(quotas)
    for _ in range(len(sizes) + 1):
        excess = 0
        for index, size in enumerate(sizes):
            if result[index] > size:
                excess += result[index] - size
                result[index] = size
        if excess == 0:
            return result
        room = [index for index, size in enumerate(sizes) if result[index] < size]
        if not room:
            return result
        extra = largest_remainder_quotas([sizes[index] for index in room], excess)
        for index, give in zip(room, extra):
            result[index] += give
    return result


def allocate_layer_quotas(sizes: list[int], seats: int) -> list[int]:
    available = sum(sizes)
    raw = largest_remainder_quotas(sizes, min(seats, available))
    return spill_excess_quotas(sizes, raw)


def _select_omni(timed: list[dict], untimed: list[dict], rng: random.Random) -> tuple[list[dict], list[dict]]:
    if len(timed) + len(untimed) < SAMPLE_EACH:
        raise ValueError("omniquery 知识不足 12 条")
    chunks, bounds = _quartiles(timed)
    layers = [*chunks, untimed]
    bounds.append({
        "quartile": "none",
        "size": len(untimed),
        "selected": 0,
        "start_time": None,
        "end_time": None,
    })
    quotas = allocate_layer_quotas([len(layer) for layer in layers], SAMPLE_EACH)
    selected: list[dict] = []
    for layer, bound, quota in zip(layers, bounds, quotas):
        picked = _shuffled(rng, layer)[:quota]
        bound["selected"] = len(picked)
        selected.extend(picked)
    if len(selected) < SAMPLE_EACH:
        raise ValueError("omniquery 知识不足 12 条")
    return selected, bounds


def _quartiles(rows: list[dict]) -> tuple[list[list[dict]], list[dict]]:
    ordered = sorted(rows, key=lambda row: (row["median_time"], row["knowledge_id"]))
    base, rem = divmod(len(ordered), 4)
    sizes = [base + (1 if index < rem else 0) for index in range(4)] if ordered else [0, 0, 0, 0]
    chunks = []
    bounds = []
    cursor = 0
    for quartile, size in enumerate(sizes, start=1):
        chunk = ordered[cursor:cursor + size]
        cursor += size
        for row in chunk:
            row["time_quartile"] = quartile
        chunks.append(chunk)
        if chunk:
            start_time = iso_time(chunk[0]["median_time"])
            end_time = iso_time(chunk[-1]["median_time"])
        else:
            start_time = end_time = None
        bounds.append({
            "quartile": quartile,
            "size": size,
            "selected": 0,
            "start_time": start_time,
            "end_time": end_time,
        })
    return chunks, bounds


def _pattern_report(rows: list[dict], selected: list[dict]) -> list[dict]:
    report = []
    for subtype in PATTERN_SOURCES:
        report.append({
            "subtype": subtype,
            "pool": sum(row["subtype"] == subtype for row in rows),
            "selected": sum(row["subtype"] == subtype for row in selected),
        })
    report.append({
        "subtype": "other",
        "pool": sum(row["subtype"] not in PATTERN_SOURCES for row in rows),
        "selected": sum(row["subtype"] not in PATTERN_SOURCES for row in selected),
    })
    return report


def _bbox(raw: str):
    parsed = json.loads(raw) if raw else None
    if not isinstance(parsed, list) or len(parsed) != 4:
        return None
    if not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in parsed):
        return None
    values = [float(value) for value in parsed]
    if (values[2] - values[0]) * (values[3] - values[1]) <= 0:
        return None
    return values


def _jpeg_ids(path: Path) -> set[int]:
    if not path.is_file():
        return set()
    conn = _ro(path)
    try:
        ready = set()
        for record in conn.execute("SELECT id, jpeg_path FROM photos"):
            jpeg = record["jpeg_path"]
            if jpeg and Path(jpeg).is_file():
                ready.add(int(record["id"]))
        return ready
    finally:
        conn.close()


def _persons(graph: sqlite3.Connection, run_db: Path, pattern_rows: list[dict]) -> list[dict]:
    numbers = sorted({number for row in pattern_rows for number in mention_numbers(row["original_text"])})
    labels = {
        record["canonical_label"]: record
        for record in graph.execute(
            "SELECT id, canonical_label, source_ids_json FROM consolidated_entities "
            "WHERE entity_type='person'"
        )
    }
    ready = _jpeg_ids(run_db)
    by_source: dict[str, list[dict]] = {}
    if ready:
        for record in graph.execute(
            "SELECT id, photo_id, source_id, bbox_json FROM context_visual_units WHERE unit_type='face'"
        ):
            if record["photo_id"] is None or int(record["photo_id"]) not in ready:
                continue
            bbox = _bbox(record["bbox_json"])
            if bbox is None:
                continue
            unit = {"unit_id": int(record["id"]), "photo_id": int(record["photo_id"]), "bbox": bbox}
            by_source.setdefault(str(record["source_id"]), []).append(unit)
    persons = []
    for number in numbers:
        label = f"人物#{number}"
        record = labels.get(label)
        if record is None:
            continue
        source_ids = json.loads(record["source_ids_json"] or "[]")
        if not isinstance(source_ids, list):
            continue
        units = []
        for source_id in source_ids:
            units.extend(by_source.get(str(source_id), []))
        faces = [
            {"unit_id": unit["unit_id"], "photo_id": unit["photo_id"], "bbox": list(unit["bbox"])}
            for unit in representative_faces(units)
        ]
        if not faces:
            continue
        persons.append({
            "cluster_id": record["id"],
            "canonical_label": label,
            "number": number,
            "faces": faces,
        })
    for index, person in enumerate(persons, start=1):
        person["p"] = index
    return persons
