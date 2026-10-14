import pytest

from mgx.graph import edge_builders
from mgx.graph.schema import ExplorerNode, connect_graph_db

FIELDS = {"ai_time": "夏季", "ai_location": "海边", "ai_event": "游泳", "environment": "户外沙滩"}
TABLES = ("ai_time_edge", "ai_location_edge", "ai_event_edge", "environment_edge")


def _nodes(left_extra=None):
    left = ExplorerNode(node_id=1, photo_id=1, payload={**FIELDS, **(left_extra or {})})
    right = ExplorerNode(node_id=2, photo_id=2, payload=dict(FIELDS))
    return left, right


def _graph(tmp_path):
    conn = connect_graph_db(tmp_path / "graph.db")
    conn.executemany("INSERT INTO nodes (id, photo_id, payload_json) VALUES (?, ?, '{}')", [(1, 1), (2, 2)])
    return conn


def test_semantic_edges_use_plain_cosine(tmp_path, monkeypatch):
    monkeypatch.setattr(edge_builders, "text_similarity", lambda l, r, cache: 0.8)
    conn = _graph(tmp_path)
    edge_builders.build_ai_semantic_edges(conn, *_nodes(), {})
    for table in TABLES:
        assert conn.execute(f"SELECT weight FROM {table}").fetchone()[0] == pytest.approx(0.8)


def test_environment_edge_skipped_when_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(edge_builders, "text_similarity", lambda l, r, cache: 0.8)
    conn = _graph(tmp_path)
    edge_builders.build_ai_semantic_edges(conn, *_nodes({"environment": ""}), {})
    assert conn.execute("SELECT COUNT(*) FROM environment_edge").fetchone()[0] == 0
