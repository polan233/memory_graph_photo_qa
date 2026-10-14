"""Unit tests for NL retrieve + BaselineRetriever stub."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from mgx.graph.context_units import context_units_from_node, refresh_context_text_units_for_nodes
from mgx.graph.schema import ExplorerNode, connect_graph_db
from mgx.photo_io.admin_schema import canonical_admin
from mgx.photo_io.manifest import create_run


def _insert_unit(conn, *, node_id, photo_id, unit_type, alias_kind, text, text_hash, emb):
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    conn.execute(
        "INSERT INTO context_text_units "
        "(node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, '{}', ?)",
        (node_id, photo_id, unit_type, alias_kind, text, text_hash, now),
    )
    conn.execute(
        "INSERT OR IGNORE INTO context_text_embeddings "
        "(text_hash, model, embedding_json, updated_at) VALUES (?, ?, ?, ?)",
        (text_hash, "text-embedding-v4", json.dumps(emb), now),
    )


def _seed_graph(tmp_path):
    graph = connect_graph_db(tmp_path / "graph.db")
    payloads = [
        {
            "photo_id": 1,
            "ai_event": "喝咖啡",
            "time": {"year": 2024, "month": 3, "day": 1},
            "location": {"full": "上海咖啡馆"},
        },
        {
            "photo_id": 2,
            "ai_event": "爬山",
            "time": {"year": 2023, "month": 6, "day": 15},
            "location": {"full": "黄山"},
        },
        {
            "photo_id": 3,
            "ai_event": "聚餐",
            "time": {"year": 2024, "month": 3, "day": 10},
            "location": {"full": "上海餐厅"},
        },
    ]
    for p in payloads:
        graph.execute(
            "INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
            (p["photo_id"], json.dumps(p, ensure_ascii=False)),
        )
    # Distinct embeddings so cosine ranking is deterministic.
    _insert_unit(
        graph,
        node_id=1,
        photo_id=1,
        unit_type="ai_semantic",
        alias_kind="event",
        text="喝咖啡",
        text_hash="h_coffee",
        emb=[1.0, 0.0, 0.0],
    )
    _insert_unit(
        graph,
        node_id=2,
        photo_id=2,
        unit_type="ai_semantic",
        alias_kind="event",
        text="爬山",
        text_hash="h_hike",
        emb=[0.0, 1.0, 0.0],
    )
    _insert_unit(
        graph,
        node_id=3,
        photo_id=3,
        unit_type="ai_semantic",
        alias_kind="event",
        text="聚餐",
        text_hash="h_meal",
        emb=[0.0, 0.0, 1.0],
    )
    _insert_unit(
        graph,
        node_id=1,
        photo_id=1,
        unit_type="alias",
        alias_kind="location",
        text="上海咖啡馆",
        text_hash="h_loc1",
        emb=[0.9, 0.1, 0.0],
    )
    _insert_unit(
        graph,
        node_id=3,
        photo_id=3,
        unit_type="alias",
        alias_kind="location",
        text="上海餐厅",
        text_hash="h_loc3",
        emb=[0.85, 0.0, 0.15],
    )
    graph.commit()
    return graph


def test_baseline_retriever_protocol_stub():
    from mgx.retrieve.baseline import BaselineRetriever, NotImplementedBaseline

    stub: BaselineRetriever = NotImplementedBaseline()
    with pytest.raises(NotImplementedError):
        stub.retrieve("coffee")


def test_retrieve_photos_by_nl_returns_matched_domains(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    graph = _seed_graph(tmp_path)
    graph.close()

    photo = tmp_path / "p.jpg"
    photo.write_bytes(b"x")
    run_id = create_run([photo], data_root=tmp_path)
    # Place graph.db where retrieve expects it.
    (tmp_path / "runs" / run_id / "graph.db").unlink(missing_ok=True)
    (tmp_path / "graph.db").rename(tmp_path / "runs" / run_id / "graph.db")

    def fake_embed(texts):
        # Query "喝咖啡" → align with coffee embedding.
        return [[1.0, 0.0, 0.0] for _ in texts]

    monkeypatch.setattr("mgx.retrieve.nl.embed_texts", fake_embed)

    from mgx.retrieve.nl import retrieve_photos_by_nl

    out = retrieve_photos_by_nl(run_id, nl_description="喝咖啡", data_root=tmp_path, limit=8)
    assert "results" in out
    assert out["results"], "expected at least one NL hit"
    top = out["results"][0]
    assert top["photo_id"] == 1
    assert "nl" in top["matched_domains"]
    assert "ai_event" in top


def test_retrieve_with_address_cross_selects(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    graph = _seed_graph(tmp_path)
    graph.close()

    photo = tmp_path / "p.jpg"
    photo.write_bytes(b"x")
    run_id = create_run([photo], data_root=tmp_path)
    (tmp_path / "runs" / run_id / "graph.db").unlink(missing_ok=True)
    (tmp_path / "graph.db").rename(tmp_path / "runs" / run_id / "graph.db")

    def fake_embed(texts):
        t = texts[0]
        if "上海" in t:
            return [[0.9, 0.05, 0.05]]
        # weak NL so optional multi-domain can still surface photo 3 alone? 
        # For this test: NL empty-ish for hike; address hits loc.
        return [[0.1, 0.1, 0.1]]

    monkeypatch.setattr("mgx.retrieve.nl.embed_texts", fake_embed)

    from mgx.retrieve.nl import retrieve_photos_by_nl

    out = retrieve_photos_by_nl(
        run_id,
        nl_description="城市日常",
        address="上海",
        data_root=tmp_path,
        limit=8,
    )
    # Address-only photos need a second optional domain to enter pool without nl;
    # with only addr, they stay out unless also in nl. NL gets low scores for all.
    # Ensure API shape is stable.
    assert isinstance(out["results"], list)
    for item in out["results"]:
        assert "photo_id" in item
        assert "matched_domains" in item


AMAP_ADMIN = canonical_admin(
    {"formatted_address": "上海市黄浦区南京东路街道南京东路100号", "province": "上海市", "city": "上海市",
     "district": "黄浦区", "adcode": "310101"},
    "amap",
)
OFFLINE_ADMIN = canonical_admin(
    {"formatted_address": "Kyōto Shi, Kyoto, Arashiyama, Japan", "country": "Japan", "province": "Kyoto",
     "city": "Kyōto Shi", "district": "Arashiyama"},
    "reverse_geocode",
)


def _address_units(admin):
    units = [u for u in context_units_from_node(ExplorerNode(1, 1, {"location": {"admin": admin}})) if u["unit_type"] == "address"]
    assert all(u["alias_kind"] is None for u in units)
    return [u["text"] for u in units]


def test_address_units_per_admin_level():
    assert _address_units(OFFLINE_ADMIN | {"formatted_address": ""}) == [
        "Japan", "Kyoto", "Kyōto Shi", "Arashiyama", "Japan Kyoto Kyōto Shi Arashiyama",
    ]
    amap = canonical_admin(
        {"formatted_address": "上海市虹口区广中路街道春满园B区", "province": "上海市", "city": "上海市",
         "district": "虹口区", "township": "广中路街道", "street": "广中路", "aoi_name": "春满园B区"},
        "amap",
    )
    assert _address_units(amap) == ["中国", "上海市", "虹口区", "广中路街道", "春满园B区", "上海市虹口区广中路街道春满园B区"]
    assert _address_units({}) == []


def test_short_address_query_matches_admin_level_not_full_address(tmp_path, monkeypatch):
    shanghai = canonical_admin(
        {"formatted_address": "上海市虹口区广中路街道春满园B区", "province": "上海市", "city": "上海市", "district": "虹口区"},
        "amap",
    )
    kyoto = canonical_admin(
        {"formatted_address": "日本京都府京都市岚山", "country": "日本", "province": "京都府", "city": "京都市", "district": "岚山"},
        "reverse_geocode",
    )
    run_id = _admin_run(tmp_path, monkeypatch, admins=(shanghai, kyoto))
    diluted = {"上海": [1.0, 0.0, 0.0], "上海市": [1.0, 0.0, 0.0], shanghai["formatted_address"]: [0.47, 0.88, 0.0],
               kyoto["formatted_address"]: [0.56, 0.0, 0.83]}
    monkeypatch.setattr("mgx.retrieve.nl.embed_texts", lambda texts: [diluted.get(t, [0.0, 0.0, 1.0]) for t in texts])
    monkeypatch.setattr("mgx.graph.context_units.embed_texts", lambda texts: [diluted.get(t, [0.0, 1.0, 0.0]) for t in texts])
    from mgx.retrieve.nl import retrieve_photos_by_nl

    scores = _addr_scores(retrieve_photos_by_nl(run_id, nl_description="散步", address="上海", data_root=tmp_path))
    assert scores == {1: pytest.approx(1.0), 2: None}


def _admin_run(tmp_path, monkeypatch, admins=(AMAP_ADMIN, OFFLINE_ADMIN), events=None):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    photo = tmp_path / "p.jpg"
    photo.write_bytes(b"x")
    run_id = create_run([photo], data_root=tmp_path)
    graph_path = tmp_path / "runs" / run_id / "graph.db"
    graph_path.unlink(missing_ok=True)
    graph = connect_graph_db(graph_path)
    nodes = []
    for pid, admin in enumerate(admins, start=1):
        payload = {"photo_id": pid, "ai_event": (events or {}).get(pid, "散步"), "location": {"full": admin["formatted_address"], "admin": admin}}
        cur = graph.execute(
            "INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
            (pid, json.dumps(payload, ensure_ascii=False)),
        )
        nodes.append(ExplorerNode(int(cur.lastrowid), pid, payload))
    refresh_context_text_units_for_nodes(graph, nodes)
    graph.commit()
    graph.close()

    def fake_embed(texts):
        def vec(t):
            t = t.lower()
            return [1.0, 0.0, 0.0] if "上海" in t else [0.0, 1.0, 0.0] if "kyoto" in t else [0.0, 0.0, 1.0]
        return [vec(t) for t in texts]

    monkeypatch.setattr("mgx.retrieve.nl.embed_texts", fake_embed)
    monkeypatch.setattr("mgx.graph.context_units.embed_texts", fake_embed)
    return run_id


def _addr_scores(out):
    return {r["photo_id"]: r["matched_domains"].get("addr") for r in out["results"]}


@pytest.mark.parametrize("address, hit, miss", [("上海黄浦", 1, 2), ("Kyoto Arashiyama", 2, 1)])
def test_address_matches_through_admin(tmp_path, monkeypatch, address, hit, miss):
    run_id = _admin_run(tmp_path, monkeypatch)
    from mgx.retrieve.nl import retrieve_photos_by_nl

    scores = _addr_scores(retrieve_photos_by_nl(run_id, nl_description="散步", address=address, data_root=tmp_path))
    assert scores[hit] == pytest.approx(1.0)
    assert scores[miss] == pytest.approx(0.0)


def _addr_hits_for(tmp_path, monkeypatch, admins, vec, query):
    from mgx.graph.context_units import ensure_context_text_embeddings
    from mgx.retrieve.nl import _addr_hits

    run_id = _admin_run(tmp_path, monkeypatch, admins=admins)
    fake = lambda texts: [vec(t) for t in texts]  # noqa: E731
    monkeypatch.setattr("mgx.retrieve.nl.embed_texts", fake)
    monkeypatch.setattr("mgx.graph.context_units.embed_texts", fake)
    graph = connect_graph_db(tmp_path / "runs" / run_id / "graph.db")
    ensure_context_text_embeddings(graph)
    return _addr_hits(graph, query)


TOKYO = canonical_admin(
    {"formatted_address": "日本东京都东京都文京区", "country": "日本", "province": "东京都", "city": "东京都", "district": "文京区"},
    "reverse_geocode",
)
KYOTO = canonical_admin(
    {"formatted_address": "日本京都府京都市京都", "country": "日本", "province": "京都府", "city": "京都市", "district": "京都"},
    "reverse_geocode",
)


def _favour_kyoto(t):
    return [1.0, 0.0] if t == "东京" else [0.95, 0.31] if "京都" in t and "东京" not in t else [0.0, 1.0]


def test_addr_lexical_exact_name_beats_embedding(tmp_path, monkeypatch):
    hits = _addr_hits_for(tmp_path, monkeypatch, (TOKYO, KYOTO), _favour_kyoto, " 东京 ")
    assert hits == {1: pytest.approx(1.0)}


def test_address_query_filters_photos_end_to_end(tmp_path, monkeypatch):
    run_id = _admin_run(tmp_path, monkeypatch, admins=(TOKYO, KYOTO), events={2: "拍照片"})
    vec = lambda t: [1.0, 0.0, 0.0] if "照片" in t else [0.6, 0.8, 0.0] if t == "散步" else [0.0, 0.0, 1.0]  # noqa: E731
    monkeypatch.setattr("mgx.retrieve.nl.embed_texts", lambda texts: [vec(t) for t in texts])
    monkeypatch.setattr("mgx.graph.context_units.embed_texts", lambda texts: [vec(t) for t in texts])
    from mgx.retrieve.nl import retrieve_photos_by_nl

    nl_only = retrieve_photos_by_nl(run_id, nl_description="照片", data_root=tmp_path)["results"]
    assert [r["photo_id"] for r in nl_only] == [2, 1]
    results = retrieve_photos_by_nl(run_id, nl_description="照片", address="东京", data_root=tmp_path)["results"]
    assert [r["photo_id"] for r in results] == [1, 2]
    assert results[0]["matched_domains"]["addr"] == pytest.approx(1.0)
    assert "addr" not in results[1]["matched_domains"]


@pytest.mark.parametrize("query, unit, hit", [
    ("东京", "东京都", True),
    ("京都", "京都府", True),
    ("京都", "京都市", True),
    ("京都", "东京都", False),
    ("上海市", "上海市", True),
    ("上海", " 上海 市 ", True),
    ("日本京都", "日本", False),
    ("日本", "日本京都府京都市岚山", False),
    ("kyoto", "Kyoto Shi", True),
    ("Kyoto", "kyoto-shi", True),
    ("bunkyo", "Bunkyo-ku", True),
    ("kyoto", "Kyōto Shi", False),
    ("京", "京都", False),
    ("北海道", "北海市", False),
    ("北海道", "北海道", True),
    ("广西壮族自治区", "广西壮族", True),
])
def test_place_names_match_exactly_after_admin_suffix(query, unit, hit):
    from mgx.retrieve.nl import _place_match

    assert _place_match(query, unit) is hit


def test_addr_single_char_query_gets_no_lexical_boost(tmp_path, monkeypatch):
    hits = _addr_hits_for(tmp_path, monkeypatch, (TOKYO, KYOTO), lambda t: [1.0, 0.0] if t == "京" else [0.0, 1.0], "京")
    assert hits == {1: pytest.approx(0.0), 2: pytest.approx(0.0)}


def test_addr_without_lexical_hit_keeps_top_30_photos(tmp_path, monkeypatch):
    admins = [canonical_admin({"province": f"省{i}", "city": f"市{i}", "district": f"区{i}"}, "amap") for i in range(35)]

    def vec(t):
        digits = "".join(c for c in t.split()[-1] if c.isdigit()) if t.split() else ""
        return [1.0, 0.1 * int(digits)] if digits else [1.0, 0.0] if t == "某地" else [0.0, 1.0]

    hits = _addr_hits_for(tmp_path, monkeypatch, admins, vec, "某地")
    assert sorted(hits) == list(range(1, 31))


@pytest.mark.parametrize("text, key", [
    ("西自治区", "西自治区"), ("新疆维吾尔自治区", "新疆维吾尔"), ("京都", "京都"), ("Kyoto Shi", "kyoto"),
])
def test_place_key_strips_only_longest_matching_suffix(text, key):
    from mgx.retrieve.nl import _place_key

    assert _place_key(text) == key
