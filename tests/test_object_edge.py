import json

import pytest

from mgx.graph import common, edge_builders
from mgx.graph.schema import ExplorerNode, connect_graph_db


def _graph_with_nodes(tmp_path, objects_by_node):
    conn = connect_graph_db(tmp_path / "graph.db")
    nodes = []
    for pid, objects in enumerate(objects_by_node, start=1):
        payload = {"photo_id": pid, "objects": objects}
        cur = conn.execute(
            "INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
            (pid, json.dumps(payload)),
        )
        nodes.append(ExplorerNode(int(cur.lastrowid), pid, payload))
    return conn, nodes


def _mock_similarity(monkeypatch, score):
    monkeypatch.setattr(common, "text_similarity", lambda l, r, cache: score if l == r else 0.1)


def test_object_edge_inserted_when_score_meets_threshold(tmp_path, monkeypatch):
    _mock_similarity(monkeypatch, 0.9)
    conn, (a, b) = _graph_with_nodes(tmp_path, [["咖啡杯", "背包"], ["咖啡杯"]])
    edge_builders.build_object_edges(conn, a, b, {})
    rows = conn.execute("SELECT * FROM object_edge").fetchall()
    assert len(rows) == 1
    assert rows[0]["weight"] == pytest.approx(0.9)
    assert json.loads(rows[0]["props_json"]) == {"matched": [["咖啡杯", "咖啡杯"]]}


def test_object_edge_skipped_below_threshold(tmp_path, monkeypatch):
    _mock_similarity(monkeypatch, 0.9)
    conn, (a, b) = _graph_with_nodes(tmp_path, [["咖啡杯"], ["自行车"]])
    edge_builders.build_object_edges(conn, a, b, {})
    assert conn.execute("SELECT COUNT(*) FROM object_edge").fetchone()[0] == 0


def test_object_edge_threshold_env_override(tmp_path, monkeypatch):
    _mock_similarity(monkeypatch, 0.9)
    monkeypatch.setenv("EXPLORER_OBJECT_EDGE_MIN_WEIGHT", "0.05")
    conn, (a, b) = _graph_with_nodes(tmp_path, [["咖啡杯"], ["自行车"]])
    edge_builders.build_object_edges(conn, a, b, {})
    assert conn.execute("SELECT COUNT(*) FROM object_edge").fetchone()[0] == 1


def test_object_edge_skipped_when_either_side_empty(tmp_path, monkeypatch):
    _mock_similarity(monkeypatch, 0.9)
    conn, (a, b) = _graph_with_nodes(tmp_path, [["咖啡杯"], []])
    edge_builders.build_object_edges(conn, a, b, {})
    assert conn.execute("SELECT COUNT(*) FROM object_edge").fetchone()[0] == 0
