import json

import pytest

from mgx.graph import edge_builders
from mgx.graph.address_similarity import admin_similarity
from mgx.graph.schema import ExplorerNode, connect_graph_db
from mgx.photo_io.admin_schema import canonical_admin


def amap(province, city, district, adcode, township=""):
    return canonical_admin(
        {"province": province, "city": city, "district": district, "adcode": adcode, "township": township}, "amap"
    )


def offline(province, city, township, district="", country="Japan"):
    return canonical_admin(
        {"country": country, "province": province, "city": city, "district": district, "township": township},
        "reverse_geocode",
    )


HUANGPU = amap("上海市", "上海市", "黄浦区", "310101", "南京东路街道")
KYOTO = offline("Kyoto", "Kyōto Shi", "Arashiyama")


def test_amap_same_adcode_is_district():
    out = admin_similarity(HUANGPU, amap("上海市", "上海市", "黄浦区", "310101", "外滩街道"))
    assert (out["admin_sim"], out["match_level"], out["matched_field"]) == (0.85, "district", "adcode")
    assert out["adcode"] == "310101"


def test_amap_other_district_is_city():
    out = admin_similarity(HUANGPU, amap("上海市", "上海市", "徐汇区", "310104"))
    assert (out["admin_sim"], out["match_level"]) == (0.70, "city")


def test_amap_other_province_is_country():
    out = admin_similarity(HUANGPU, amap("福建省", "厦门市", "思明区", "350203"))
    assert (out["admin_sim"], out["match_level"], out["matched_field"]) == (0.25, "country", "country")
    assert "mismatch" not in out


def test_offline_levels():
    same = admin_similarity(KYOTO, offline("Kyoto", "Kyōto Shi", "Arashiyama"))
    assert (same["admin_sim"], same["match_level"], same["matched_field"]) == (0.90, "township", "township")
    gion = admin_similarity(KYOTO, offline("Kyoto", "Kyōto Shi", "Gion"))
    assert (gion["admin_sim"], gion["match_level"]) == (0.70, "city")
    tokyo = admin_similarity(KYOTO, offline("Tokyo", "Tokyo", "Shibuya", "Shibuya-ku"))
    assert (tokyo["admin_sim"], tokyo["match_level"]) == (0.25, "country")


def test_offline_japan_vs_amap_china():
    out = admin_similarity(KYOTO, HUANGPU)
    assert (out["admin_sim"], out["match_level"], out["mismatch"]) == (0.0, "country", True)


def test_same_province_name_in_other_country_is_mismatch():
    out = admin_similarity(offline("Punjab", "Lahore", "", country="Pakistan"), offline("Punjab", "Amritsar", "", country="India"))
    assert (out["admin_sim"], out["match_level"], out["mismatch"]) == (0.0, "country", True)


def test_level_empty_on_both_sides_is_skipped():
    a, b = amap("广东省", "东莞市", "", "", "南城街道"), amap("广东省", "东莞市", "", "", "南城街道")
    assert admin_similarity(a, b)["match_level"] == "township"


def test_level_empty_on_one_side_stops():
    out = admin_similarity(offline("Tokyo", "Tokyo", "Kōraku", "Bunkyō-ku"), offline("Tokyo", "Tokyo", "Kōraku"))
    assert (out["admin_sim"], out["match_level"]) == (0.70, "city")


def test_weight_env_override(monkeypatch):
    monkeypatch.setenv("EXPLORER_ADMIN_WEIGHT_CITY", "0.6")
    assert admin_similarity(KYOTO, offline("Kyoto", "Kyōto Shi", "Gion"))["admin_sim"] == 0.6


def test_missing_admin_is_none():
    assert admin_similarity(KYOTO, {}) is None


def _nodes(tmp_path, locations):
    conn = connect_graph_db(tmp_path / "graph.db")
    nodes = []
    for pid, location in enumerate(locations, start=1):
        payload = {"photo_id": pid, "location": location}
        cur = conn.execute(
            "INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
            (pid, json.dumps(payload, ensure_ascii=False)),
        )
        nodes.append(ExplorerNode(int(cur.lastrowid), pid, payload))
    return conn, nodes


def _edges(conn):
    return [(r["weight"], json.loads(r["props_json"] or "null")) for r in conn.execute("SELECT * FROM address_edge")]


def test_edge_props_from_hierarchy(tmp_path, monkeypatch):
    monkeypatch.setattr(edge_builders, "text_similarity", lambda *a: pytest.fail("text similarity used"))
    conn, (a, b) = _nodes(tmp_path, [
        {"full": "上海市黄浦区", "admin": HUANGPU},
        {"full": "上海市徐汇区", "admin": amap("上海市", "上海市", "徐汇区", "310104")},
    ])
    edge_builders.build_address_edge(conn, a, b, {})
    assert _edges(conn) == [(0.70, {
        "match_level": "city", "matched_field": "city", "city": "上海市", "district": "黄浦区",
        "adcode": "310101", "sources": ["amap"],
    })]


def test_edge_mismatch_props_and_mixed_sources(tmp_path):
    conn, (a, b) = _nodes(tmp_path, [{"admin": HUANGPU}, {"admin": KYOTO}])
    edge_builders.build_address_edge(conn, a, b, {})
    assert _edges(conn) == [(0.0, {
        "match_level": "country", "matched_field": "country", "mismatch": True, "sources": ["amap", "reverse_geocode"],
    })]


def test_edge_country_level_match_has_no_mismatch(tmp_path):
    conn, (a, b) = _nodes(tmp_path, [{"admin": HUANGPU}, {"admin": amap("福建省", "厦门市", "思明区", "350203")}])
    edge_builders.build_address_edge(conn, a, b, {})
    [(weight, props)] = _edges(conn)
    assert weight == 0.25 and props["match_level"] == "country" and "mismatch" not in props


def test_edge_mismatch_dropped_by_min_weight(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPLORER_ADDRESS_EDGE_MIN_WEIGHT", "0.1")
    conn, (a, b) = _nodes(tmp_path, [{"admin": HUANGPU}, {"admin": KYOTO}])
    edge_builders.build_address_edge(conn, a, b, {})
    assert _edges(conn) == []


def test_edge_falls_back_to_text_without_admin(tmp_path, monkeypatch):
    monkeypatch.setattr(edge_builders, "text_similarity", lambda l, r, cache: 0.42)
    conn, (a, b) = _nodes(tmp_path, [{"full": "上海市黄浦区", "admin": HUANGPU}, {"full": "上海外滩", "admin": {}}])
    edge_builders.build_address_edge(conn, a, b, {})
    assert _edges(conn) == [(0.42, None)]
