"""Build the ask matrix cache for one run."""

from __future__ import annotations

from pathlib import Path

from mgx.baseline.store import connect_baseline_db
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir


def warm_ask_matrices(run_id: str, *, data_root: Path) -> dict[str, int]:
    from mgx.ask.baseline_retrieve import _FIELDS
    from mgx.ask.graph_retrieve import _ADDRESS_KINDS, _UNIT_KINDS
    from mgx.ask.index import (
        BASELINE_KNOWLEDGE_TYPES,
        GRAPH_KNOWLEDGE_TYPES,
        baseline_field_vectors,
        graph_unit_vectors,
        knowledge_matrix,
    )

    rdir = run_dir(run_id, data_root=data_root)
    stats: dict[str, int] = {}
    if (rdir / "graph.db").is_file():
        conn = connect_graph_db(rdir / "graph.db")
        try:
            kinds = []
            for item in list(_UNIT_KINDS.values()) + [_ADDRESS_KINDS]:
                key = tuple(item)
                if key not in kinds:
                    kinds.append(key)
                    graph_unit_vectors(conn, item)
            knowledge_matrix(conn, GRAPH_KNOWLEDGE_TYPES)
        finally:
            conn.close()
        stats["graph"] = len(kinds) + 1
    if (rdir / "baseline.db").is_file():
        conn = connect_baseline_db(rdir / "baseline.db")
        try:
            fields = []
            for item in _FIELDS.values():
                key = tuple(item)
                if key not in fields:
                    fields.append(key)
                    baseline_field_vectors(conn, item)
            knowledge_matrix(conn, BASELINE_KNOWLEDGE_TYPES)
        finally:
            conn.close()
        stats["baseline"] = len(fields) + 1
    return stats
