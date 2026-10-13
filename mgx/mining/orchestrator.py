"""Knowledge mining orchestration: consolidation → triple pattern mining → baseline mining."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict

from mgx.config import DATA_ROOT
from mgx.graph.schema import connect_graph_db
from mgx.mining.consolidation import run_full_consolidation
from mgx.mining.face_units import sync_face_units
from mgx.mining.knowledge.baseline import run_baseline_knowledge_mining
from mgx.mining.triple import run_triple_pattern_mining
from mgx.photo_io.manifest import run_dir

logger = logging.getLogger(__name__)


def _count(conn, knowledge_type: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM akb_knowledge WHERE knowledge_type=?", (knowledge_type,)
    ).fetchone()[0]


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
    consolidation = run_full_consolidation(conn)
    conn.commit()
    conn.close()
    logger.info("consolidation done face_units=%s stats=%s", face_units, consolidation)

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
        "consolidation": consolidation,
        "triple": triple,
        "baseline": baseline,
        "pattern_count": _count(conn, "pattern"),
        "baseline_count": _count(conn, "baseline"),
    }
    conn.close()
    return result
