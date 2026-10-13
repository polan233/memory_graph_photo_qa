from mgx.graph.schema import EDGE_TABLES, connect_graph_db


def test_edge_tables_no_sam():
    assert "object_edge" in EDGE_TABLES
    assert "sam_edge" not in EDGE_TABLES


def test_graph_db_has_object_edge_and_no_sam_tables(tmp_path):
    conn = connect_graph_db(tmp_path / "graph.db")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "object_edge" in tables
    assert not any("sam" in t for t in tables)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(object_edge)")}
    assert cols == {"id", "source_node_id", "target_node_id", "weight", "props_json"}
