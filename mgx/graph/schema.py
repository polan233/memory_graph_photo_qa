"""Explorer graph SQLite schema (SAM edges replaced by VLM object edges)."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

NODE_TYPE_MEMORY = "memory"

EDGE_TABLES = (
    "time_year_edge",
    "time_season_edge",
    "time_month_edge",
    "time_day_edge",
    "address_edge",
    "person_edge",
    "vision_edge",
    "ai_time_edge",
    "ai_location_edge",
    "ai_event_edge",
    "environment_edge",
    "object_edge",
)

# Edge tables that carry extra columns or a stricter default threshold.
PERSON_EDGE_TABLE = "person_edge"
STRICT_EDGE_TABLES = frozenset({"person_edge", "object_edge"})
GENERIC_EDGE_TABLES = tuple(name for name in EDGE_TABLES if name != PERSON_EDGE_TABLE)


def edge_min_weight(table_name: str) -> float:
    """Per-table env override `EXPLORER_<TABLE>_MIN_WEIGHT`; person/object default 0.5."""
    raw = os.getenv(f"EXPLORER_{table_name.upper()}_MIN_WEIGHT")
    if raw not in (None, ""):
        return float(raw)
    if table_name in STRICT_EDGE_TABLES:
        return 0.5
    return float(os.getenv("EXPLORER_EDGE_MIN_WEIGHT", "0.0"))


def _edge_table_sql(table_name: str) -> str:
    return f"""
CREATE TABLE IF NOT EXISTS {table_name} (
    id TEXT PRIMARY KEY,
    source_node_id INTEGER NOT NULL,
    target_node_id INTEGER NOT NULL,
    weight REAL NOT NULL,
    props_json TEXT,
    FOREIGN KEY (source_node_id) REFERENCES nodes(id) ON DELETE CASCADE,
    FOREIGN KEY (target_node_id) REFERENCES nodes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_{table_name}_source ON {table_name}(source_node_id);
CREATE INDEX IF NOT EXISTS idx_{table_name}_target ON {table_name}(target_node_id);
"""


_NODES_DDL = """
CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER,
    type TEXT NOT NULL DEFAULT 'memory',
    payload_json TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_nodes_photo_id_memory
    ON nodes(photo_id) WHERE photo_id IS NOT NULL AND type = 'memory';
CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
"""

_PERSON_EDGE_DDL = """
CREATE TABLE IF NOT EXISTS person_edge (
    id TEXT PRIMARY KEY,
    source_node_id INTEGER NOT NULL,
    target_node_id INTEGER NOT NULL,
    source_face_id TEXT NOT NULL,
    target_face_id TEXT NOT NULL,
    weight REAL NOT NULL,
    props_json TEXT,
    FOREIGN KEY (source_node_id) REFERENCES nodes(id) ON DELETE CASCADE,
    FOREIGN KEY (target_node_id) REFERENCES nodes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_person_edge_source ON person_edge(source_node_id);
CREATE INDEX IF NOT EXISTS idx_person_edge_target ON person_edge(target_node_id);
CREATE INDEX IF NOT EXISTS idx_person_edge_faces ON person_edge(source_face_id, target_face_id);
"""

_CONTEXT_TEXT_UNITS_DDL = """
CREATE TABLE IF NOT EXISTS context_text_units (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id INTEGER NOT NULL,
    photo_id INTEGER,
    unit_type TEXT NOT NULL,
    alias_kind TEXT,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    payload_json TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (node_id) REFERENCES nodes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_context_text_units_node_id ON context_text_units(node_id);
CREATE INDEX IF NOT EXISTS idx_context_text_units_photo_id ON context_text_units(photo_id);
CREATE INDEX IF NOT EXISTS idx_context_text_units_text_hash ON context_text_units(text_hash);
"""

_CONTEXT_TEXT_EMBEDDINGS_DDL = """
CREATE TABLE IF NOT EXISTS context_text_embeddings (
    text_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (text_hash, model)
);
"""

# Face units only (no SAM slices); synced from run.db before consolidation.
_CONTEXT_VISUAL_UNITS_DDL = """
CREATE TABLE IF NOT EXISTS context_visual_units (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id INTEGER NOT NULL,
    photo_id INTEGER,
    unit_type TEXT NOT NULL,
    source_id TEXT NOT NULL,
    image_url TEXT,
    bbox_json TEXT,
    payload_json TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (node_id) REFERENCES nodes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_context_visual_units_node_id ON context_visual_units(node_id);
CREATE INDEX IF NOT EXISTS idx_context_visual_units_source_id ON context_visual_units(source_id);

CREATE TABLE IF NOT EXISTS context_visual_embeddings (
    visual_unit_id INTEGER NOT NULL,
    model TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (visual_unit_id, model),
    FOREIGN KEY (visual_unit_id) REFERENCES context_visual_units(id) ON DELETE CASCADE
);
"""

_MINING_DDL = """
CREATE TABLE IF NOT EXISTS consolidated_entities (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    canonical_label TEXT,
    entity_kind TEXT,
    source_ids_json TEXT NOT NULL,
    extra_json TEXT,
    confidence REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ce_type ON consolidated_entities(entity_type);
CREATE INDEX IF NOT EXISTS idx_ce_kind ON consolidated_entities(entity_kind);

CREATE TABLE IF NOT EXISTS akb_knowledge (
    id TEXT PRIMARY KEY,
    knowledge_type TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    knowledge_json TEXT NOT NULL,
    confidence REAL,
    source_run_id TEXT,
    title_embedding_json TEXT,
    summary_embedding_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ak_knowledge_type ON akb_knowledge(knowledge_type);

CREATE TABLE IF NOT EXISTS akb_knowledge_entities (
    knowledge_id TEXT NOT NULL,
    consolidated_entity_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    PRIMARY KEY (knowledge_id, consolidated_entity_id),
    FOREIGN KEY (knowledge_id) REFERENCES akb_knowledge(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    knowledge_id TEXT NOT NULL,
    model TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (knowledge_id, model)
);
"""

GRAPH_DDL = "\n".join(
    [
        _NODES_DDL,
        *[_edge_table_sql(name) for name in GENERIC_EDGE_TABLES],
        _PERSON_EDGE_DDL,
        _CONTEXT_TEXT_UNITS_DDL,
        _CONTEXT_TEXT_EMBEDDINGS_DDL,
        _CONTEXT_VISUAL_UNITS_DDL,
        _MINING_DDL,
    ]
)


def connect_graph_db(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(GRAPH_DDL)
    return conn


@dataclass
class ExplorerNode:
    node_id: int
    photo_id: Optional[int]
    payload: Dict[str, Any]
    node_type: str = NODE_TYPE_MEMORY
