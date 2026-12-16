"""OmniQuery-baseline evidence for one question: per-field domains over baseline.db, cross selection, omniquery knowledge."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from mgx.ask.index import BASELINE_KNOWLEDGE_TYPES, baseline_field_vectors, search_knowledge, top_scores
from mgx.ask.plan import domain_queries
from mgx.ask.select import select_photos
from mgx.baseline.store import connect_baseline_db
from mgx.retrieve.nl import _place_key

DOMAIN_LIMIT = 30
_FIELDS = {
    "main": ["caption"],
    "event": ["activity"],
    "environment": ["environment"],
    "objects": ["object"],
    "fuzzy_time": ["fuzzy_time"],
    "location": ["fuzzy_location", "address_full"],
    "text": ["ocr"],
}


def exif_range_hits(conn: sqlite3.Connection, time_range: dict[str, str]) -> dict[int, float]:
    start, end = time_range["start"], time_range["end"]
    return {
        int(pid): 1.0
        for pid, exif in conn.execute("SELECT photo_id, exif_time FROM photo_info")
        if exif and start <= str(exif)[:10] <= end
    }


def location_hits(conn: sqlite3.Connection, address: str, vec: list[float]) -> dict[int, float]:
    query = _place_key(address)
    lexical = {
        int(pid): 1.0
        for pid, full in conn.execute("SELECT photo_id, address_full FROM photo_info")
        if len(query) >= 2 and query in _place_key(full)
    }
    if lexical:
        return lexical
    keys, matrix = baseline_field_vectors(conn, _FIELDS["location"])
    return top_scores(keys, matrix, [vec], DOMAIN_LIMIT)


def baseline_domains(conn: sqlite3.Connection, plan: dict[str, Any], qvec: dict[str, list[float]]) -> dict[str, dict[int, float]]:
    hits: dict[str, dict[int, float]] = {}
    for domain, texts in domain_queries(plan).items():
        if domain == "location":
            hits[domain] = location_hits(conn, texts[0], qvec[texts[0]])
            continue
        keys, matrix = baseline_field_vectors(conn, _FIELDS[domain])
        hits[domain] = top_scores(keys, matrix, [qvec[t] for t in texts], DOMAIN_LIMIT)
    if plan["time_range"]:
        hits["time_range"] = exif_range_hits(conn, plan["time_range"])
    return hits


def _photo_details(conn: sqlite3.Connection, photo_ids: list[int]) -> dict[int, dict]:
    if not photo_ids:
        return {}
    rows = conn.execute(
        "SELECT photo_id, jpeg_path, exif_time, address_full, caption, all_text FROM photo_info "
        f"WHERE photo_id IN ({','.join('?' * len(photo_ids))})",
        photo_ids,
    ).fetchall()
    return {
        int(pid): {
            "image_path": jpeg or "", "time": exif or "", "location": address or "",
            "text": caption or "", "ocr": all_text or "",
        }
        for pid, jpeg, exif, address, caption, all_text in rows
    }


def baseline_evidence(
    db_path: Path,
    plan: dict[str, Any],
    qvec: dict[str, list[float]],
    *,
    photo_limit: int,
    knowledge_limit: int,
    knowledge_min_score: float = 0.0,
) -> dict[str, Any]:
    conn = connect_baseline_db(db_path)
    try:
        hits = baseline_domains(conn, plan, qvec)
        photos = select_photos(hits, limit=photo_limit)
        details = _photo_details(conn, [p["photo_id"] for p in photos])
        photos = [{**p, **details.get(p["photo_id"], {})} for p in photos]
        main_vecs = [qvec[t] for t in domain_queries(plan)["main"]]
        knowledge = search_knowledge(
            conn, BASELINE_KNOWLEDGE_TYPES, main_vecs, knowledge_limit, min_score=knowledge_min_score
        )
    finally:
        conn.close()
    return {"photos": photos, "knowledge": knowledge, "domain_hits": {d: len(h) for d, h in hits.items()}}
