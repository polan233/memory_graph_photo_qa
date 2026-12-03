from mgx.baseline.store import connect_baseline_db
from mgx.graph.context_units import context_units_from_node
from mgx.graph.schema import ExplorerNode, connect_graph_db


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_context_units_include_environment_and_ocr():
    node = ExplorerNode(1, 1, {"environment": " 室内咖啡馆 ", "text_blocks": ["星巴克", "星巴克", " ", "营业中"]})
    units = [(u["unit_type"], u["alias_kind"], u["text"]) for u in context_units_from_node(node)]
    assert ("environment", None, "室内咖啡馆") in units
    assert [t for kind, _, t in units if kind == "ocr"] == ["星巴克", "营业中"]


def test_context_units_skip_empty_environment_and_ocr():
    units = context_units_from_node(ExplorerNode(1, 1, {"environment": "", "text_blocks": []}))
    assert not [u for u in units if u["unit_type"] in ("environment", "ocr")]


def test_graph_db_has_knowledge_embeddings(tmp_path):
    assert "knowledge_embeddings" in _tables(connect_graph_db(tmp_path / "graph.db"))


def test_baseline_db_has_retrieval_tables(tmp_path):
    assert {"knowledge_embeddings", "photo_field_embeddings", "baseline_meta"} <= _tables(
        connect_baseline_db(tmp_path / "baseline.db")
    )
