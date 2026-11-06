import pytest

from mgx.baseline.store import connect_baseline_db
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir


def _dbs(run_id, root):
    rdir = run_dir(run_id, data_root=root)
    return rdir / "graph.db", rdir / "baseline.db"


def _count(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def test_embed_unique_dedupes_and_batches(ask_embed):
    from mgx.ask.index import embed_unique

    out = embed_unique(["咖啡"] * 3 + [f"t{i}" for i in range(12)] + [""])
    assert set(out) == {"咖啡", *(f"t{i}" for i in range(12))}
    assert sorted(len(c) for c in ask_embed) == [3, 10]


def test_backfill_inserts_missing_units_and_keeps_alias(ask_run):
    from mgx.ask.index import backfill_graph_units

    run_id, root = ask_run
    conn = connect_graph_db(_dbs(run_id, root)[0])
    conn.execute("DELETE FROM context_text_units WHERE unit_type IN ('environment', 'ocr')")
    conn.execute("INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
                 " VALUES (1, 1, 'alias', 'event', '喝咖啡', 'h', '{}', 'now')")
    assert backfill_graph_units(conn) == 5
    assert _count(conn, "SELECT COUNT(*) FROM context_text_units WHERE unit_type='alias'") == 1
    assert _count(conn, "SELECT COUNT(*) FROM context_text_units WHERE unit_type='environment'") == 4
    assert backfill_graph_units(conn) == 0


def test_backfill_keeps_retrieve_photos_by_nl_results(ask_run):
    from mgx.ask.index import backfill_graph_units
    from mgx.retrieve.nl import retrieve_photos_by_nl

    run_id, root = ask_run
    graph_path = _dbs(run_id, root)[0]
    conn = connect_graph_db(graph_path)
    conn.execute("DELETE FROM context_text_units WHERE unit_type IN ('environment', 'ocr')")
    conn.commit()
    before = retrieve_photos_by_nl(run_id, nl_description="喝咖啡", address="上海", data_root=root)
    backfill_graph_units(conn)
    conn.commit()
    conn.close()
    assert retrieve_photos_by_nl(run_id, nl_description="喝咖啡", address="上海", data_root=root) == before


def test_sync_knowledge_embeddings_tracks_text_and_deletes(ask_run, ask_embed):
    from mgx.ask.index import GRAPH_KNOWLEDGE_TYPES, sync_knowledge_embeddings

    run_id, root = ask_run
    conn = connect_graph_db(_dbs(run_id, root)[0])
    assert sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES) == 2
    calls = len(ask_embed)
    assert sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES) == 0
    assert len(ask_embed) == calls
    conn.execute("UPDATE akb_knowledge SET summary='用户在上海喝拿铁' WHERE id='k_pat'")
    conn.execute("DELETE FROM akb_knowledge WHERE id='k_win'")
    assert sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES) == 1
    assert [r[0] for r in conn.execute("SELECT knowledge_id FROM knowledge_embeddings")] == ["k_pat"]


def test_sync_knowledge_embeddings_keeps_other_types_and_drops_blank(ask_run):
    from mgx.ask.index import GRAPH_KNOWLEDGE_TYPES, sync_knowledge_embeddings
    from mgx.graph.common import TEXT_EMBED_MODEL

    run_id, root = ask_run
    conn = connect_graph_db(_dbs(run_id, root)[0])
    sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES)
    conn.execute(
        "INSERT INTO knowledge_embeddings (knowledge_id, model, text_hash, embedding_json, updated_at)"
        " VALUES ('k_odd', ?, 'h', '[0]', 'now')",
        (TEXT_EMBED_MODEL,),
    )
    sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES)
    assert _count(conn, "SELECT COUNT(*) FROM knowledge_embeddings WHERE knowledge_id='k_odd'") == 1
    conn.execute("UPDATE akb_knowledge SET title='', summary='' WHERE id='k_pat'")
    sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES)
    assert _count(conn, "SELECT COUNT(*) FROM knowledge_embeddings WHERE knowledge_id='k_pat'") == 0
    assert _count(conn, "SELECT COUNT(*) FROM knowledge_embeddings WHERE knowledge_id='k_odd'") == 1


def test_sync_photo_field_embeddings_replaces_changed_field(ask_run, ask_embed):
    from mgx.ask.index import sync_photo_field_embeddings

    run_id, root = ask_run
    conn = connect_baseline_db(_dbs(run_id, root)[1])
    assert sync_photo_field_embeddings(conn) == 29
    calls = len(ask_embed)
    assert sync_photo_field_embeddings(conn) == 0
    assert len(ask_embed) == calls
    conn.execute("UPDATE photo_info SET caption='山顶日出' WHERE photo_id=2")
    assert sync_photo_field_embeddings(conn) == 1
    assert [r[0] for r in conn.execute("SELECT text FROM photo_field_embeddings WHERE photo_id=2 AND field='caption'")] == ["山顶日出"]
    assert _count(conn, "SELECT COUNT(*) FROM photo_field_embeddings") == 29


def test_search_knowledge_filters_types(ask_run):
    from mgx.ask.index import BASELINE_KNOWLEDGE_TYPES, GRAPH_KNOWLEDGE_TYPES, embed_unique, ensure_ask_index, search_knowledge

    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    graph_path, baseline_path = _dbs(run_id, root)
    query = embed_unique(["上海咖啡"])["上海咖啡"]
    graph = search_knowledge(connect_graph_db(graph_path), GRAPH_KNOWLEDGE_TYPES, [query], 6)
    assert [k["id"] for k in graph] == ["k_pat", "k_win"]
    assert graph[0]["score"] == pytest.approx(1.0, abs=1e-3)
    base = search_knowledge(connect_baseline_db(baseline_path), BASELINE_KNOWLEDGE_TYPES, [query], 6)
    assert [k["id"] for k in base] == ["b_omni"]
    assert [k["id"] for k in search_knowledge(
        connect_graph_db(graph_path), GRAPH_KNOWLEDGE_TYPES, [query], 8, min_score=0.55
    )] == ["k_pat"]


def test_top_scores_takes_max_over_queries_and_keys():
    import numpy as np

    from mgx.ask.index import top_scores

    keys = [1, 1, 2]
    matrix = np.asarray([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]], dtype=np.float32)
    assert top_scores(keys, matrix, [[1.0, 0.0], [0.0, 1.0]], 5) == {1: pytest.approx(1.0), 2: pytest.approx(0.8)}
    assert top_scores(keys, matrix, [[1.0, 0.0]], 1) == {1: pytest.approx(1.0)}
    assert top_scores([], matrix, [[1.0, 0.0]], 5) == {}


def test_ensure_ask_index_skips_missing_baseline(ask_run):
    from mgx.ask.index import ensure_ask_index

    run_id, root = ask_run
    _dbs(run_id, root)[1].unlink()
    stats = ensure_ask_index(run_id, data_root=root)
    assert set(stats) == {"graph_units", "graph_unit_embeddings", "graph_knowledge"}
    assert stats["graph_knowledge"] == 2


def test_graph_unit_vectors_second_read_skips_json(ask_run, monkeypatch):
    from mgx.ask.index import ensure_ask_index, graph_unit_vectors
    from mgx.ask.matrix_cache import clear_matrix_cache

    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    conn = connect_graph_db(_dbs(run_id, root)[0])
    kinds = [("ai_semantic", "event"), ("alias", "event")]
    first_keys, first_matrix = graph_unit_vectors(conn, kinds)
    clear_matrix_cache()

    def boom(*args, **kwargs):
        raise AssertionError("json parse")

    # Disk cache parses keys with stdlib json.loads; patch the embedding rebuild instead.
    monkeypatch.setattr("mgx.ask.index._matrix", boom)
    keys, matrix = graph_unit_vectors(conn, kinds)
    assert list(keys) == list(first_keys)
    assert matrix.shape == first_matrix.shape
    conn.close()


def test_warm_ask_matrices_writes_npz(ask_run):
    from mgx.ask.index import ensure_ask_index
    from mgx.ask.warm import warm_ask_matrices

    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    stats = warm_ask_matrices(run_id, data_root=root)
    assert stats["graph"] >= 1
    assert stats["baseline"] >= 1
    files = list((run_dir(run_id, data_root=root) / "ask_matrices").glob("*.npz"))
    assert files
