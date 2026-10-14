"""Mining readers compute on the canonical admin of any geocoding source."""

import json

import pytest

from mgx.graph.schema import connect_graph_db
from mgx.mining.agents.EvolvingPatternMiningAgent.tools import _extract_counts, _quick_divergence_by_ids
from mgx.mining.agents.StablePatternMiningAgent.tools import _scan_location_patterns
from mgx.mining.knowledge.evidence_collector import collect_evidence
from mgx.mining.segments import auto_segments
from mgx.photo_io.admin_schema import canonical_admin

KYOTO = canonical_admin(
    {"formatted_address": "Kyōto Shi, Kyoto, Arashiyama, Japan", "country": "Japan",
     "province": "Kyoto", "city": "Kyōto Shi", "district": "Arashiyama"},
    "reverse_geocode",
)
XIAMEN = canonical_admin(
    {"formatted_address": "福建省厦门市思明区", "province": "福建省", "city": "厦门市", "district": "思明区"}, "amap"
)


@pytest.fixture
def admin_graph(tmp_path):
    conn = connect_graph_db(tmp_path / "graph.db")
    photos = [(1, "2025-04-01T10:00:00", KYOTO), (2, "2025-04-01T12:00:00", KYOTO), (3, "2025-05-01T09:00:00", XIAMEN)]
    for photo_id, ts, admin in photos:
        payload = {
            "photo_id": photo_id,
            "time": {"absolute": ts, "year": 2025, "month": int(ts[5:7]), "day": int(ts[8:10])},
            "location": {"full": admin["formatted_address"], "admin": admin},
        }
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    conn.commit()
    return conn


def test_stable_by_city(admin_graph):
    assert _scan_location_patterns(admin_graph)["by_city"] == {"Kyōto Shi": 2, "厦门市": 1}


def test_evolving_location_dims(admin_graph):
    assert _extract_counts({1, 2, 3}, "location_city", admin_graph) == {"Kyōto Shi": 2, "厦门市": 1}
    assert _extract_counts({1, 3}, "location_province", admin_graph) == {"Kyoto": 1, "福建省": 1}
    assert _extract_counts({1}, "location_district", admin_graph) == {"Arashiyama": 1}
    assert _quick_divergence_by_ids({1, 2}, {3}, admin_graph) == 1.0


def test_segments_named_by_offline_city(admin_graph):
    names = [s["name"] for s in auto_segments(admin_graph)["segments"]]
    assert names == ["2025-04-01 Kyōto Shi", "2025-05-01 厦门市"]


def test_evidence_address_from_location(admin_graph):
    by_pid = {e["photo_id"]: e["address"] for e in collect_evidence(admin_graph, [1, 3])}
    assert by_pid == {1: "Kyōto Shi, Kyoto, Arashiyama, Japan", 3: "福建省厦门市思明区"}


def test_evidence_address_from_admin_when_full_empty(admin_graph):
    admin = canonical_admin({"province": "Kyoto", "city": "Kyōto Shi", "country": "Japan"}, "reverse_geocode")
    admin_graph.execute(
        "UPDATE nodes SET payload_json = ? WHERE photo_id = 2",
        (json.dumps({"photo_id": 2, "location": {"full": "", "admin": admin}}, ensure_ascii=False),),
    )
    assert collect_evidence(admin_graph, [2])[0]["address"] == "Japan Kyoto Kyōto Shi"
