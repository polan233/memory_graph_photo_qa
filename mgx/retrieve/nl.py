"""NL multi-domain photo retrieval over a run's graph.db (no Flask / session)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mgx.config import DATA_ROOT
from mgx.graph.common import cosine_similarity, embed_texts
from mgx.graph.context_units import (
    DEFAULT_MODEL,
    ensure_context_text_embeddings,
    search_context_text_units_by_embedding,
)
from mgx.graph.schema import ExplorerNode, NODE_TYPE_MEMORY, connect_graph_db
from mgx.photo_io.manifest import run_dir

_NL_UNIT_TYPES = ["raw_narration", "this_photo_memory", "related_memory", "object"]
_RETRIEVE_LIMIT = 16


def cross_select_pool(domain_hits: dict[str, dict[int, float]], *, nl_key: str) -> set[int]:
    """Photos hit by `nl_key`, plus photos hit by at least two other domains."""
    nl_photos = set(domain_hits.get(nl_key, {}).keys())
    optional_count: dict[int, int] = {}
    for key, hits in domain_hits.items():
        if key == nl_key:
            continue
        for pid in hits:
            optional_count[pid] = optional_count.get(pid, 0) + 1
    return nl_photos | {pid for pid, count in optional_count.items() if count >= 2}


def cross_select_photos(
    domain_hits: dict[str, dict[int, float]], *, nl_key: str, limit: int
) -> list[int]:
    pool = cross_select_pool(domain_hits, nl_key=nl_key)

    def _hit_count(pid: int) -> int:
        return sum(1 for k in domain_hits if pid in domain_hits[k])

    ranked = sorted(
        pool,
        key=lambda pid: (_hit_count(pid), domain_hits.get(nl_key, {}).get(pid, 0.0)),
        reverse=True,
    )
    return ranked[:limit]


def _embed_domain(
    graph_conn,
    query: str,
    *,
    alias_kinds=None,
    unit_types=None,
) -> dict[int, float]:
    text = (query or "").strip()
    if not text:
        return {}
    vec = embed_texts([text])[0]
    rows = search_context_text_units_by_embedding(
        graph_conn,
        vec,
        model=DEFAULT_MODEL,
        alias_kinds=alias_kinds,
        unit_types=unit_types,
        limit=30,
    )
    out: dict[int, float] = {}
    for r in rows:
        pid = r.get("photo_id")
        if pid is None:
            continue
        out[int(pid)] = max(out.get(int(pid), 0.0), float(r.get("score") or 0.0))
    return out


_ROMAN_ADMIN_SUFFIXES = (" shi", "-shi", "-ku", " ku")
_ADMIN_SUFFIXES = ("特别行政区", "自治区", "自治州", "自治县", "街道", "省", "市", "区", "县", "都", "府", "州", "镇", "乡")
_ADDR_TOP_PHOTOS = 30


def _strip_suffix(text: str, suffixes) -> str | None:
    suffix = next((s for s in suffixes if text.endswith(s)), "")
    return text[: -len(suffix)] if suffix and len(text) - len(suffix) >= 2 else None


def _place_key(text: str) -> str:
    """Lowercased, whitespace-free name without its longest trailing admin suffix (kept when the rest is under 2 chars)."""
    text = str(text or "").strip().lower()
    roman = _strip_suffix(text, _ROMAN_ADMIN_SUFFIXES)
    if roman is not None:
        return "".join(roman.split())
    text = "".join(text.split())
    return _strip_suffix(text, _ADMIN_SUFFIXES) or text


def _place_match(query: str, unit: str) -> bool:
    a, b = _place_key(query), _place_key(unit)
    return len(a) >= 2 and a == b


def _addr_hits(graph_conn, address: str) -> dict[int, float]:
    """Photos whose address unit names the query place (score 1.0); without any, the top photos by max cosine
    over their location tags and address units."""
    text = (address or "").strip()
    if not text:
        return {}
    vec = embed_texts([text])[0]
    rows = graph_conn.execute(
        "SELECT u.photo_id, u.unit_type, u.text, u.text_hash, e.embedding_json FROM context_text_units u "
        "JOIN context_text_embeddings e ON e.text_hash = u.text_hash AND e.model = ? "
        "WHERE u.photo_id IS NOT NULL AND (u.unit_type = 'address' OR (u.unit_type = 'alias' AND u.alias_kind = 'location'))",
        (DEFAULT_MODEL,),
    ).fetchall()
    by_hash: dict[str, float] = {}
    semantic: dict[int, float] = {}
    lexical: set[int] = set()
    for pid, unit_type, unit_text, h, emb in rows:
        if h not in by_hash:
            by_hash[h] = cosine_similarity(vec, json.loads(emb))
        semantic[int(pid)] = max(semantic.get(int(pid), 0.0), by_hash[h])
        if unit_type == "address" and _place_match(text, unit_text):
            lexical.add(int(pid))
    if lexical:
        return {pid: 1.0 for pid in lexical}
    top = sorted(semantic, key=semantic.__getitem__, reverse=True)[:_ADDR_TOP_PHOTOS]
    return {pid: semantic[pid] for pid in top}


def _time_struct_hits(
    graph_conn, time_range: dict[str, Any] | None
) -> dict[int, float]:
    if not time_range:
        return {}
    start, end = time_range.get("start"), time_range.get("end")
    if not start or not end:
        return {}

    def _key(t: dict[str, Any]) -> tuple[int, int, int] | None:
        y, m, d = t.get("year"), t.get("month"), t.get("day")
        if not isinstance(y, int):
            return None
        return (y, m if isinstance(m, int) else 1, d if isinstance(d, int) else 1)

    def _parse(s: str) -> tuple[int, int, int]:
        parts = str(s).split("-")
        nums = [int(p) for p in parts[:3] if p.isdigit()]
        while len(nums) < 3:
            nums.append(1)
        return (nums[0], nums[1], nums[2])

    lo, hi = _parse(start), _parse(end)
    out: dict[int, float] = {}
    for node in _load_memory_nodes(graph_conn):
        if node.photo_id is None:
            continue
        key = _key((node.payload or {}).get("time") or {})
        if key is not None and lo <= key <= hi:
            out[int(node.photo_id)] = 1.0
    return out


def _load_memory_nodes(graph_conn) -> list[ExplorerNode]:
    rows = graph_conn.execute(
        "SELECT id, photo_id, type, payload_json FROM nodes WHERE type = ?",
        (NODE_TYPE_MEMORY,),
    ).fetchall()
    out: list[ExplorerNode] = []
    for r in rows:
        payload = json.loads(r["payload_json"] or "{}")
        if not isinstance(payload, dict):
            payload = {}
        out.append(
            ExplorerNode(
                node_id=int(r["id"]),
                photo_id=int(r["photo_id"]) if r["photo_id"] is not None else None,
                payload=payload,
                node_type=str(r["type"] or NODE_TYPE_MEMORY),
            )
        )
    return out


def _load_node_by_photo_id(graph_conn, photo_id: int) -> ExplorerNode | None:
    row = graph_conn.execute(
        "SELECT id, photo_id, type, payload_json FROM nodes "
        "WHERE photo_id = ? AND type = ? LIMIT 1",
        (int(photo_id), NODE_TYPE_MEMORY),
    ).fetchone()
    if row is None:
        return None
    payload = json.loads(row["payload_json"] or "{}")
    if not isinstance(payload, dict):
        payload = {}
    return ExplorerNode(
        node_id=int(row["id"]),
        photo_id=int(row["photo_id"]) if row["photo_id"] is not None else None,
        payload=payload,
        node_type=str(row["type"] or NODE_TYPE_MEMORY),
    )


def retrieve_photos_by_nl(
    run_id: str,
    *,
    nl_description: str,
    time_range: dict[str, Any] | None = None,
    address: str | None = None,
    time_alias: str | None = None,
    people_names: list[str] | None = None,
    limit: int = _RETRIEVE_LIMIT,
    data_root: Path | None = None,
    graph_db_path: Path | None = None,
    exclude_photo_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Multi-domain NL retrieve against a run's graph.db (local photo_id)."""
    root = (data_root or DATA_ROOT).expanduser().resolve()
    db_path = Path(graph_db_path) if graph_db_path else run_dir(run_id, data_root=root) / "graph.db"
    if not db_path.is_file():
        return {"results": [], "run_id": run_id, "error": f"graph.db not found: {db_path}"}

    excluded = {int(p) for p in (exclude_photo_ids or [])}
    graph_conn = connect_graph_db(db_path)
    try:
        ensure_context_text_embeddings(graph_conn)
        graph_conn.commit()

        domain_hits: dict[str, dict[int, float]] = {}
        domain_hits["nl"] = _embed_domain(
            graph_conn, nl_description, unit_types=_NL_UNIT_TYPES
        )
        for pid, sc in _embed_domain(
            graph_conn,
            nl_description,
            unit_types=["ai_semantic"],
            alias_kinds=["event"],
        ).items():
            domain_hits["nl"][pid] = max(domain_hits["nl"].get(pid, 0.0), sc)

        if time_range:
            domain_hits["time_struct"] = _time_struct_hits(graph_conn, time_range)
        if address:
            domain_hits["addr"] = _addr_hits(graph_conn, address)
        if time_alias:
            domain_hits["time_alias"] = _embed_domain(
                graph_conn, time_alias, unit_types=["alias"], alias_kinds=["time"]
            )
        if people_names:
            people_hits: dict[int, float] = {}
            for name in people_names:
                for pid, sc in _embed_domain(
                    graph_conn, name, unit_types=["alias"], alias_kinds=["person"]
                ).items():
                    people_hits[pid] = max(people_hits.get(pid, 0.0), sc)
            domain_hits["people"] = people_hits

        selected = cross_select_photos(
            domain_hits, nl_key="nl", limit=max(int(limit) * 2, int(limit))
        )

        results: list[dict[str, Any]] = []
        for pid in selected:
            if pid in excluded:
                continue
            if len(results) >= int(limit):
                break
            node = _load_node_by_photo_id(graph_conn, pid)
            payload = (node.payload if node else {}) or {}
            evidence = {
                dom: round(hits[pid], 4)
                for dom, hits in domain_hits.items()
                if pid in hits
            }
            results.append(
                {
                    "photo_id": pid,
                    "ai_event": payload.get("ai_event"),
                    "time": payload.get("time"),
                    "location": payload.get("location"),
                    "matched_domains": evidence,
                }
            )
        return {"results": results, "run_id": run_id}
    finally:
        graph_conn.close()
