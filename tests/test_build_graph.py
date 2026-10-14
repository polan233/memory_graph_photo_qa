import io
import json
import sqlite3

from PIL import Image

from mgx.graph.repository import build_graph_for_run
from mgx.photo_io.admin_schema import canonical_admin
from mgx.photo_io.db import connect_run_db, insert_faces
from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run, run_dir


def _setup_run(tmp_path, monkeypatch, n=2):
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("NO_METADATA", "1")
    photos = []
    for i in range(n):
        p = tmp_path / f"p{i}.jpg"
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), color=(i, 2, 3)).save(buf, format="JPEG")
        p.write_bytes(buf.getvalue())
        photos.append(p)
    run_id = create_run(photos, data_root=tmp_path)
    ingest_run(run_id, data_root=tmp_path)
    return run_id


def _write_vlm(run_id, tmp_path, photo_id, **fields):
    d = run_dir(run_id, data_root=tmp_path) / "cache" / "vlm"
    d.mkdir(parents=True, exist_ok=True)
    data = {"photo_id": photo_id, "caption": "", "activity": "", "fuzzy_time": "",
            "fuzzy_location": "", "objects": [], **fields}
    (d / f"{photo_id}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_build_graph_for_run_creates_object_edge_without_sam(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    _write_vlm(run_id, tmp_path, 1, caption="喝咖啡", objects=["咖啡杯", "背包"], environment="室内咖啡馆", all_text="拿铁")
    _write_vlm(run_id, tmp_path, 2, caption="街景", objects=["咖啡杯"], environment="室内咖啡馆")
    conn = connect_run_db(run_dir(run_id, data_root=tmp_path) / "run.db")
    insert_faces(conn, 1, [{"bbox": [0, 0, 4, 4], "score": 0.9, "landmarks": None, "embedding": [1.0, 0.0]}])
    insert_faces(conn, 2, [{"bbox": [1, 1, 5, 5], "score": 0.9, "landmarks": None, "embedding": [1.0, 0.0]}])
    conn.commit()
    conn.close()

    out = build_graph_for_run(run_id, data_root=tmp_path)

    assert out["node_count"] == 2
    assert out["object_edge_count"] == 1
    assert out["person_edge_count"] == 1
    graph = sqlite3.connect(out["db_path"])
    payloads = [json.loads(r[0]) for r in graph.execute("SELECT payload_json FROM nodes ORDER BY photo_id")]
    assert payloads[0]["objects"] == ["咖啡杯", "背包"]
    assert out["environment_edge_count"] == 1
    assert payloads[0]["environment"] == "室内咖啡馆"
    assert payloads[0]["all_text"] == "拿铁" and payloads[1]["all_text"] == ""
    assert payloads[0]["text_blocks"] == []
    assert all("sam_slices" not in p and "photo_embedding" not in p for p in payloads)
    assert all("embedding" not in f for p in payloads for f in p["people"]["faces"])
    unit_types = {r[0] for r in graph.execute("SELECT DISTINCT unit_type FROM context_text_units")}
    assert {"object", "ai_semantic"} <= unit_types


def _set_admin(run_id, tmp_path, admins):
    conn = connect_run_db(run_dir(run_id, data_root=tmp_path) / "run.db")
    for photo_id, admin in admins.items():
        conn.execute(
            "UPDATE photos SET address_full = ?, address_admin_json = ? WHERE id = ?",
            (admin.get("formatted_address", ""), json.dumps(admin, ensure_ascii=False), photo_id),
        )
    conn.commit()
    conn.close()


def _payloads(db_path):
    graph = sqlite3.connect(db_path)
    return [json.loads(r[0]) for r in graph.execute("SELECT payload_json FROM nodes ORDER BY photo_id")]


def test_legacy_admin_canonicalized_on_read(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    _set_admin(run_id, tmp_path, {1: {"province": "上海市", "city": "上海市", "extra": "x"}})
    out = build_graph_for_run(run_id, data_root=tmp_path)
    admin, empty = (p["location"]["admin"] for p in _payloads(out["db_path"]))
    assert admin == canonical_admin({"province": "上海市", "city": "上海市"}, "amap")
    assert admin["country"] == "中国" and "extra" not in admin
    assert empty == {}


def test_empty_stored_admin_stays_empty(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    _set_admin(run_id, tmp_path, {1: {}, 2: {"province": "", "source": "amap"}})
    out = build_graph_for_run(run_id, data_root=tmp_path)
    assert [p["location"]["admin"] for p in _payloads(out["db_path"])] == [{}, {}]
    units = sqlite3.connect(out["db_path"]).execute("SELECT COUNT(*) FROM context_text_units WHERE unit_type='address'")
    assert units.fetchone()[0] == 0


def test_offline_admins_get_district_address_edge(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    kyoto = canonical_admin(
        {"formatted_address": "Kyōto Shi, Kyoto, Arashiyama, Japan", "country": "Japan",
         "province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama"},
        "reverse_geocode",
    )
    _set_admin(run_id, tmp_path, {1: kyoto, 2: kyoto})
    out = build_graph_for_run(run_id, data_root=tmp_path)
    assert out["address_edge_count"] == 1
    weight, props = sqlite3.connect(out["db_path"]).execute("SELECT weight, props_json FROM address_edge").fetchone()
    props = json.loads(props)
    assert weight == 0.85 and props["match_level"] == "district" and props["sources"] == ["reverse_geocode"]
    assert all(p["location"]["admin"] == kyoto for p in _payloads(out["db_path"]))
    units = sqlite3.connect(out["db_path"]).execute(
        "SELECT text FROM context_text_units WHERE unit_type='address' AND photo_id=1 ORDER BY id"
    )
    assert [r[0] for r in units] == ["Japan", "Kyoto", "Kyōto Shi", "Arashiyama", "Kyōto Shi, Kyoto, Arashiyama, Japan"]


def test_build_graph_for_run_without_vlm_cache_has_no_object_edges(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    out = build_graph_for_run(run_id, data_root=tmp_path)
    assert out["node_count"] == 2 and out["object_edge_count"] == 0
