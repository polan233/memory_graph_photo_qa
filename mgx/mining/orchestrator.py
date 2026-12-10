"""Knowledge mining orchestration: tags → consolidation → triple pattern mining → baseline mining.

Triple pattern mining ends with a plain-text rewrite of pattern title and summary.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict

from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.graph.context_units import ensure_context_text_embeddings
from mgx.graph.schema import connect_graph_db
from mgx.mining.consolidation import run_full_consolidation
from mgx.mining.face_units import sync_face_units
from mgx.mining.knowledge.baseline import run_baseline_knowledge_mining
from mgx.mining.segments import segment_report
from mgx.mining.tagging import generate_tags
from mgx.mining.triple import run_triple_pattern_mining
from mgx.photo_io.manifest import run_dir

logger = logging.getLogger(__name__)


def _count(conn, knowledge_type: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM akb_knowledge WHERE knowledge_type=?", (knowledge_type,)
    ).fetchone()[0]


def _tags_cache_dir(run_id: str, graph_path: Path) -> Path:
    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else graph_path.parent
    return base / "cache" / "tags"


def run_mining(
    run_id: str,
    *,
    graph_db_path: str | Path | None = None,
    data_root: Path | None = None,
) -> Dict[str, Any]:
    graph_path = Path(graph_db_path) if graph_db_path else run_dir(run_id, data_root=data_root or DATA_ROOT) / "graph.db"
    if not graph_path.exists():
        raise FileNotFoundError(f"graph.db not found for run {run_id}: {graph_path}")
    run_db = graph_path.parent / "run.db"

    conn = connect_graph_db(graph_path)
    face_units = sync_face_units(conn, run_db) if run_db.exists() else 0
    tags = generate_tags(conn, cache_dir=_tags_cache_dir(run_id, graph_path))
    ensure_context_text_embeddings(conn)
    consolidation = run_full_consolidation(conn)
    segments = segment_report(conn)
    conn.commit()
    conn.close()
    logger.info("consolidation done face_units=%s tags=%s stats=%s segments=%s", face_units, tags, consolidation, segments)

    triple = run_triple_pattern_mining(str(graph_path))
    logger.info("triple pattern mining done %s", triple)

    conn = connect_graph_db(graph_path)
    try:
        baseline = run_baseline_knowledge_mining(conn, run_id=run_id)
    except Exception as exc:
        logger.exception("baseline knowledge mining failed (non-blocking)")
        baseline = {"error": str(exc)}
    result = {
        "run_id": run_id,
        "graph_db": str(graph_path),
        "face_units": face_units,
        "tags": tags,
        "consolidation": consolidation,
        "segments": segments,
        "triple": triple,
        "baseline": baseline,
        "pattern_count": _count(conn, "pattern"),
        "baseline_count": _count(conn, "baseline"),
    }
    conn.close()

    from mgx.mining.triple import _write_report_json
    _write_report_json(str(graph_path), "mining.json", result)
    return result
