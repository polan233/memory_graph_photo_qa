from mgx.mining.agents.StablePatternMiningAgent.prompts import STABLE_PATTERN_MINING_SYSTEM_PROMPT
from mgx.mining.agents.StablePatternMiningAgent.tools import (
    _cross_analyze,
    _scan_event_patterns,
    _scan_location_patterns,
    _scan_people_patterns,
    _scan_time_patterns,
)


def test_scans_read_canonical_tags_and_face_clusters(tagged_graph):
    assert _scan_location_patterns(tagged_graph)["by_ai_type"] == {"火锅店": 2, "海边": 1}
    assert "location_aliases_top" not in _scan_location_patterns(tagged_graph)
    assert _scan_time_patterns(tagged_graph)["time_tags_top"] == [{"label": "夏季", "count": 3}]
    assert _scan_people_patterns(tagged_graph)["persons_top"] == [{"name": "人物#1", "count": 2, "ratio": 0.667}]
    assert _scan_event_patterns(tagged_graph)["event_labels_top"] == [{"label": "聚餐", "count": 2, "ratio": 0.667}]


def test_cross_analyze_new_sources(tagged_graph):
    top = _cross_analyze(tagged_graph, {"dim_a": "person", "dim_b": "location_ai_type"})["top_pairs"]
    assert top[0] == {"dim_a_val": "人物#1", "dim_b_val": "火锅店", "count": 2, "unique_photos": 2}
    top = _cross_analyze(tagged_graph, {"dim_a": "fuzzy_time", "dim_b": "event"})["top_pairs"]
    assert top[0] == {"dim_a_val": "夏季", "dim_b_val": "聚餐", "count": 2, "unique_photos": 2}


def test_cross_analyze_unique_photos(tagged_graph):
    res = _cross_analyze(tagged_graph, {"dim_a": "person", "dim_b": "location_ai_type"})
    top = res["top_pairs"][0]
    assert top["unique_photos"] >= 1
    assert top["count"] >= top["unique_photos"]


def test_prompt_has_no_human_alias_wording():
    for word in ("别名", "文硕", "家人", "time_aliases_top", "person_aliases_top", "location_aliases_top"):
        assert word not in STABLE_PATTERN_MINING_SYSTEM_PROMPT
    assert "fuzzy_time" in STABLE_PATTERN_MINING_SYSTEM_PROMPT
    assert "5-9 张" in STABLE_PATTERN_MINING_SYSTEM_PROMPT
    assert "结束前覆盖" in STABLE_PATTERN_MINING_SYSTEM_PROMPT
