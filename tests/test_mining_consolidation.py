import json
import sqlite3

from mgx.graph.schema import ExplorerNode, connect_graph_db
from mgx.graph.context_units import refresh_context_text_units_for_nodes
from mgx.mining.consolidation import run_full_consolidation
from mgx.mining.face_units import sync_face_units
from mgx.mining.knowledge.seed_expansion import build_photo_entity_index
from mgx.mining.knowledge.seed_selection import select_seeds


def _graph_with_objects(path, objects_by_photo):
    conn = connect_graph_db(path)
    nodes = []
    for photo_id, objects in objects_by_photo.items():
        payload = {"photo_id": photo_id, "objects": objects, "time": {"absolute": f"2024-0{photo_id}-01"}}
        cur = conn.execute(
            "INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
            (photo_id, json.dumps(payload, ensure_ascii=False)),
        )
        nodes.append(ExplorerNode(node_id=int(cur.lastrowid), photo_id=photo_id, payload=payload))
    refresh_context_text_units_for_nodes(conn, nodes)
    conn.commit()
    return conn


def test_text_objects_cluster_into_object_entities(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    conn = _graph_with_objects(
        tmp_path / "graph.db",
        {1: ["咖啡杯", "背包"], 2: ["咖啡杯 "], 3: ["咖啡杯", "雨伞"], 4: ["雨伞"]},
    )

    stats = run_full_consolidation(conn)

    rows = conn.execute(
        "SELECT canonical_label, extra_json FROM consolidated_entities WHERE entity_type='object'"
    ).fetchall()
    by_label = {r["canonical_label"]: json.loads(r["extra_json"]) for r in rows}
    assert stats["object_clusters"] == 2
    assert by_label["咖啡杯"]["photo_ids"] == [1, 2, 3]
    assert by_label["雨伞"]["photo_ids"] == [3, 4]
    assert "背包" not in by_label

    _, entity_index = build_photo_entity_index(conn)
    object_entities = [e for e in entity_index.values() if e["entity_kind"] == "object"]
    assert {e["entity_label"] for e in object_entities} == {"咖啡杯", "雨伞"}
    seeds = select_seeds(conn, total_photos=4, min_seed_coverage=2, max_seed_coverage_ratio=0.9)
    assert {"咖啡杯", "雨伞"} <= {s["entity_label"] for s in seeds if s["entity_type"] == "object"}

    run_full_consolidation(conn)
    assert conn.execute("SELECT COUNT(*) FROM consolidated_entities").fetchone()[0] == 2


def _run_db_with_faces(path, faces):
    run = sqlite3.connect(str(path))
    run.execute("CREATE TABLE faces (id INTEGER PRIMARY KEY, photo_id INTEGER, bbox_json TEXT,"
                " score REAL, landmarks_json TEXT, embedding_json TEXT)")
    for face_id, photo_id, emb in faces:
        run.execute("INSERT INTO faces VALUES (?, ?, '[0,0,1,1]', 0.9, NULL, ?)",
                    (face_id, photo_id, json.dumps(emb)))
    run.commit()
    run.close()
    return path


def test_sync_face_units_feeds_person_clusters(tmp_path):
    conn = _graph_with_objects(tmp_path / "graph.db", {1: [], 2: [], 3: []})
    same, other = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
    run_db = _run_db_with_faces(tmp_path / "run.db", [(10, 1, same), (11, 2, same), (12, 3, other)])

    assert sync_face_units(conn, run_db) == 3
    assert sync_face_units(conn, run_db) == 3
    stats = run_full_consolidation(conn)

    assert stats["face_clusters"] == 1
    row = conn.execute("SELECT canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person'").fetchone()
    assert row["canonical_label"] == "人物#1"
    assert sorted(json.loads(row["source_ids_json"])) == ["10", "11"]
    seeds = select_seeds(conn, total_photos=3)
    person = [s for s in seeds if s["entity_type"] == "person"]
    assert person and person[0]["photo_count"] == 2 and person[0]["entity_label"] == "人物#1"


def test_person_numbering_follows_photo_count(tmp_path):
    conn = _graph_with_objects(tmp_path / "graph.db", {1: [], 2: [], 3: [], 4: []})
    a, b = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
    run_db = _run_db_with_faces(tmp_path / "run.db", [
        (10, 1, a), (11, 1, a), (12, 1, a), (13, 2, a),
        (20, 2, b), (21, 3, b), (22, 4, b),
    ])
    sync_face_units(conn, run_db)
    run_full_consolidation(conn)
    labels = {
        r["canonical_label"]: sorted(json.loads(r["source_ids_json"]))
        for r in conn.execute("SELECT canonical_label, source_ids_json FROM consolidated_entities WHERE entity_type='person'")
    }
    assert labels == {"人物#1": ["20", "21", "22"], "人物#2": ["10", "11", "12", "13"]}


def test_person_numbering_tie_breaks_by_first_face_unit(tmp_path):
    conn = _graph_with_objects(tmp_path / "graph.db", {1: [], 2: [], 3: [], 4: []})
    a, b = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
    sync_face_units(conn, _run_db_with_faces(tmp_path / "run.db", [(10, 1, a), (11, 2, a), (20, 3, b), (21, 4, b)]))
    for _ in range(20):
        run_full_consolidation(conn)
        first = conn.execute(
            "SELECT source_ids_json FROM consolidated_entities WHERE entity_type='person' AND canonical_label='人物#1'"
        ).fetchone()
        assert sorted(json.loads(first["source_ids_json"])) == ["10", "11"]
