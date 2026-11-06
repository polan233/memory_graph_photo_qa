"""Retrieval embedding tables for the ask flow: backfill and cosine search over graph.db and baseline.db."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

from mgx.ask.matrix_cache import cached_matrix
from mgx.baseline.store import connect_baseline_db
from mgx.concurrency import thread_map
from mgx.graph.common import TEXT_EMBED_MODEL, embed_texts
from mgx.graph.context_units import context_units_from_node, ensure_context_text_embeddings, text_hash
from mgx.graph.schema import ExplorerNode, connect_graph_db
from mgx.photo_io.manifest import run_dir

GRAPH_KNOWLEDGE_TYPES = ("pattern", "baseline")
BASELINE_KNOWLEDGE_TYPES = ("omniquery",)
_BACKFILL_UNIT_TYPES = ("environment", "ocr")
_EMBED_BATCH = 10
_BASELINE_TEXT_FIELDS = ("caption", "activity", "environment", "fuzzy_time", "fuzzy_location", "address_full")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _marks(items: Sequence[Any]) -> str:
    return ",".join("?" * len(items))


def embed_unique(texts: Iterable[str]) -> dict[str, list[float]]:
    """One embedding per distinct non-empty text; batches of 10 submitted concurrently."""
    unique = list(dict.fromkeys(t for t in texts if t))
    batches = [unique[i : i + _EMBED_BATCH] for i in range(0, len(unique), _EMBED_BATCH)]
    vectors = [v for batch in thread_map(embed_texts, batches) for v in batch]
    return {t: [float(x) for x in v] for t, v in zip(unique, vectors)}


def backfill_graph_units(conn: sqlite3.Connection) -> int:
    """Insert environment/ocr units for nodes that lack them; never deletes units (mining alias tags live there)."""
    present = {
        (int(r[0]), str(r[1]))
        for r in conn.execute(
            f"SELECT DISTINCT node_id, unit_type FROM context_text_units WHERE unit_type IN ({_marks(_BACKFILL_UNIT_TYPES)})",
            _BACKFILL_UNIT_TYPES,
        )
    }
    now = _now()
    rows = []
    for r in conn.execute("SELECT id, photo_id, payload_json FROM nodes WHERE type='memory'").fetchall():
        node = ExplorerNode(int(r[0]), r[1], json.loads(r[2] or "{}"))
        for u in context_units_from_node(node):
            if u["unit_type"] in _BACKFILL_UNIT_TYPES and (node.node_id, u["unit_type"]) not in present:
                rows.append((node.node_id, node.photo_id, u["unit_type"], None, u["text"], text_hash(u["text"]), "{}", now))
    conn.executemany(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def sync_knowledge_embeddings(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> int:
    """Embed `title + "\\n" + summary` for the requested types; re-embed when the hash changes.

    Drop a row only when that knowledge id is gone, or when a requested row's text is blank.
    """
    rows = conn.execute(
        f"SELECT id, title, summary FROM akb_knowledge WHERE knowledge_type IN ({_marks(knowledge_types)})",
        list(knowledge_types),
    ).fetchall()
    wanted = {str(r[0]): f"{r[1] or ''}\n{r[2] or ''}".strip() for r in rows}
    live = {str(r[0]) for r in conn.execute("SELECT id FROM akb_knowledge")}
    have = {str(r[0]): str(r[1]) for r in conn.execute(
        "SELECT knowledge_id, text_hash FROM knowledge_embeddings WHERE model=?", (model,)
    )}
    conn.executemany(
        "DELETE FROM knowledge_embeddings WHERE knowledge_id=? AND model=?",
        [(kid, model) for kid in have if kid not in live or (kid in wanted and not wanted[kid])],
    )
    pending = {kid: text for kid, text in wanted.items() if text and have.get(kid) != text_hash(text)}
    vectors = embed_unique(pending.values())
    now = _now()
    conn.executemany(
        "INSERT OR REPLACE INTO knowledge_embeddings (knowledge_id, model, text_hash, embedding_json, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        [(kid, model, text_hash(text), json.dumps(vectors[text]), now) for kid, text in pending.items()],
    )
    return len(pending)


def _json_list(value: Any) -> list[str]:
    items = json.loads(value) if isinstance(value, str) and value else value or []
    return [s for s in (str(x).strip() for x in items) if s]


def baseline_field_texts(row: dict) -> list[tuple[str, str]]:
    pairs = [(f, str(row.get(f) or "").strip()) for f in _BASELINE_TEXT_FIELDS]
    pairs += [("object", t) for t in _json_list(row.get("objects"))]
    pairs += [("ocr", t) for t in _json_list(row.get("text_blocks"))]
    return list(dict.fromkeys((f, t) for f, t in pairs if t))


def sync_photo_field_embeddings(conn: sqlite3.Connection, *, model: str = TEXT_EMBED_MODEL) -> int:
    """Keep one row per (photo, field, text) of photo_info; rows whose text changed are replaced."""
    cols = ("photo_id", *_BASELINE_TEXT_FIELDS, "objects", "text_blocks")
    wanted: dict[tuple[int, str, str], str] = {}
    for r in conn.execute(f"SELECT {', '.join(cols)} FROM photo_info").fetchall():
        row = dict(zip(cols, r))
        for field, text in baseline_field_texts(row):
            wanted[(int(row["photo_id"]), field, text_hash(text))] = text
    have = {(int(r[0]), str(r[1]), str(r[2])) for r in conn.execute(
        "SELECT photo_id, field, text_hash FROM photo_field_embeddings WHERE model=?", (model,)
    )}
    conn.executemany(
        "DELETE FROM photo_field_embeddings WHERE photo_id=? AND field=? AND text_hash=? AND model=?",
        [(*key, model) for key in have - wanted.keys()],
    )
    missing = {key: text for key, text in wanted.items() if key not in have}
    if not missing:
        return 0
    known = dict(conn.execute(
        "SELECT text_hash, embedding_json FROM photo_field_embeddings WHERE model=? GROUP BY text_hash", (model,)
    ).fetchall())
    vectors = embed_unique(text for (_, _, h), text in missing.items() if h not in known)
    conn.executemany(
        "INSERT INTO photo_field_embeddings (photo_id, field, text, text_hash, model, embedding_json) VALUES (?, ?, ?, ?, ?, ?)",
        [(pid, field, text, h, model, known.get(h) or json.dumps(vectors[text])) for (pid, field, h), text in missing.items()],
    )
    return len(missing)


def ensure_ask_index(run_id: str, *, data_root: Path) -> dict[str, int]:
    """Backfill every retrieval embedding the ask flow reads; missing databases are skipped."""
    rdir = run_dir(run_id, data_root=data_root)
    stats: dict[str, int] = {}
    if (rdir / "graph.db").is_file():
        conn = connect_graph_db(rdir / "graph.db")
        try:
            stats["graph_units"] = backfill_graph_units(conn)
            stats["graph_unit_embeddings"] = ensure_context_text_embeddings(conn)["embedded"]
            stats["graph_knowledge"] = sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES)
            conn.commit()
        finally:
            conn.close()
    if (rdir / "baseline.db").is_file():
        conn = connect_baseline_db(rdir / "baseline.db")
        try:
            stats["baseline_fields"] = sync_photo_field_embeddings(conn)
            stats["baseline_knowledge"] = sync_knowledge_embeddings(conn, BASELINE_KNOWLEDGE_TYPES)
            conn.commit()
        finally:
            conn.close()
    return stats


def _matrix(rows: list[tuple[Any, str]]) -> tuple[list, np.ndarray]:
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    matrix = np.asarray([json.loads(emb) for _, emb in rows], dtype=np.float32)
    matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)
    return [key for key, _ in rows], matrix


def top_scores(keys: list, matrix: np.ndarray, query_vecs: list[list[float]], limit: int) -> dict:
    """Max cosine over the query vectors per key (keys may repeat), best `limit` keys in score order."""
    if not keys or not query_vecs:
        return {}
    queries = np.asarray(query_vecs, dtype=np.float32)
    queries /= np.maximum(np.linalg.norm(queries, axis=1, keepdims=True), 1e-12)
    best: dict = {}
    for key, score in zip(keys, (matrix @ queries.T).max(axis=1).tolist()):
        if score > best.get(key, -2.0):
            best[key] = score
    ranked = sorted(best, key=best.__getitem__, reverse=True)[: int(limit)]
    return {key: float(best[key]) for key in ranked}


def graph_unit_vectors(
    conn: sqlite3.Connection, kinds: Sequence[tuple[str, str | None]], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list[int], np.ndarray]:
    name = "units-" + model + "-" + ",".join(f"{unit}|{kind or '-'}" for unit, kind in kinds)

    def load():
        clauses, params = [], []
        for unit_type, alias_kind in kinds:
            clauses.append("(u.unit_type=? AND u.alias_kind=?)" if alias_kind else "u.unit_type=?")
            params += [unit_type, alias_kind] if alias_kind else [unit_type]
        rows = conn.execute(
            "SELECT u.photo_id, e.embedding_json FROM context_text_units u "
            "JOIN context_text_embeddings e ON e.text_hash=u.text_hash AND e.model=? "
            f"WHERE u.photo_id IS NOT NULL AND ({' OR '.join(clauses)})",
            [model, *params],
        ).fetchall()
        return _matrix([(int(r[0]), r[1]) for r in rows])

    return cached_matrix(conn, name, load)


def baseline_field_vectors(
    conn: sqlite3.Connection, fields: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list[int], np.ndarray]:
    name = "fields-" + model + "-" + ",".join(fields)

    def load():
        rows = conn.execute(
            f"SELECT photo_id, embedding_json FROM photo_field_embeddings WHERE model=? AND field IN ({_marks(fields)})",
            [model, *fields],
        ).fetchall()
        return _matrix([(int(r[0]), r[1]) for r in rows])

    return cached_matrix(conn, name, load)


def knowledge_matrix(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list, np.ndarray]:
    name = "knowledge-" + model + "-" + ",".join(knowledge_types)

    def load():
        rows = conn.execute(
            "SELECT k.id, e.embedding_json FROM akb_knowledge k "
            "JOIN knowledge_embeddings e ON e.knowledge_id=k.id AND e.model=? "
            f"WHERE k.knowledge_type IN ({_marks(knowledge_types)})",
            [model, *knowledge_types],
        ).fetchall()
        return _matrix([(str(r[0]), r[1]) for r in rows])

    return cached_matrix(conn, name, load)


def search_knowledge(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], query_vecs: list[list[float]], limit: int,
    *, min_score: float = 0.0, model: str = TEXT_EMBED_MODEL,
) -> list[dict]:
    scores = top_scores(*knowledge_matrix(conn, knowledge_types, model=model), query_vecs, limit)
    scores = {kid: score for kid, score in scores.items() if score >= min_score}
    if not scores:
        return []
    meta = {str(r[0]): r for r in conn.execute(
        f"SELECT id, knowledge_type, title, summary, knowledge_json FROM akb_knowledge WHERE id IN ({_marks(list(scores))})",
        list(scores),
    )}
    return [
        {
            "id": kid,
            "knowledge_type": meta[kid][1],
            "title": meta[kid][2],
            "summary": meta[kid][3],
            "source": json.loads(meta[kid][4] or "{}").get("source"),
            "score": round(score, 4),
        }
        for kid, score in scores.items()
    ]
