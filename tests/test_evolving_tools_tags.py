import json
from collections import Counter

from mgx.graph.schema import connect_graph_db
from mgx.mining.agents.EvolvingPatternMiningAgent.prompts import EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
from mgx.mining.agents.EvolvingPatternMiningAgent.tools import (
    _compute_distribution,
    _extract_counts,
    _resolve_photo_ids,
    list_time_segments,
    suggest_exploration_plan,
)


def test_dimensions_read_tags_and_face_clusters(tagged_graph):
    assert _extract_counts({1, 2, 3}, "location_alias", tagged_graph) == Counter({"火锅店": 2, "海边": 1})
    assert _extract_counts({1, 2, 3}, "person", tagged_graph) == Counter({"人物#1": 2})
    assert _extract_counts({1, 2, 3}, "fuzzy_time", tagged_graph) == Counter({"夏季": 3})
    assert _compute_distribution(None, "ai_event", tagged_graph) == [{"value": "聚餐", "count": 2, "pct": "100.0%"}]
    assert _compute_distribution(None, "narration", tagged_graph) == []


def _two_trip_graph(tmp_path):
    conn = connect_graph_db(tmp_path / "trips.db")
    photos = [(i, f"2025-07-12T{9 + i:02d}:00:00", "厦门市") for i in range(1, 5)]
    photos += [(i, f"2025-08-01T{i:02d}:00:00", "杭州市") for i in range(5, 8)]
    for photo_id, ts, city in photos:
        payload = {
            "photo_id": photo_id,
            "time": {"absolute": ts, "year": 2025, "month": int(ts[5:7]), "day": int(ts[8:10])},
            "location": {"admin": {"city": city}},
        }
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    conn.commit()
    return conn


def test_time_segments_come_from_exif(tmp_path):
    conn = _two_trip_graph(tmp_path)
    listed = list_time_segments(conn, {})
    assert listed["mode"] == "fallback"
    assert [(s["alias"], s["photo_count"], s["cities"]) for s in listed["segments"]] == [
        ("2025-07-12 厦门市", 4, ["厦门市"]),
        ("2025-08-01 杭州市", 3, ["杭州市"]),
    ]
    assert _resolve_photo_ids("2025-07-12 厦门市", conn) == {1, 2, 3, 4}
    assert _resolve_photo_ids("2025-08", conn) == {5, 6, 7}
    plan = suggest_exploration_plan(conn, {"min_photos": 3})
    assert plan["total_pairs"] == 1
    assert (plan["same_point"][0]["alias_a"], plan["same_point"][0]["alias_b"]) == ("2025-07-12 厦门市", "2025-08-01 杭州市")
    assert "narration" not in plan["recommended_dimensions"] and "fuzzy_time" in plan["recommended_dimensions"]


def test_prompt_has_no_human_input_wording():
    for word in ("narration", "别名", "用户语义标签", "暑假"):
        assert word not in EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
    assert "fuzzy_time" in EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
