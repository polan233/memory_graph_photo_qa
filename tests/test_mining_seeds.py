from conftest import insert_alias_unit
from mgx.graph.schema import connect_graph_db
from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import _format_photo_text
from mgx.mining.knowledge.evidence_collector import collect_evidence
from mgx.mining.knowledge.seed_expansion import build_photo_entity_index
from mgx.mining.knowledge.seed_selection import select_seeds


def test_tag_seeds_are_tier1_with_canonical_counts(tagged_graph):
    seeds = select_seeds(tagged_graph, total_photos=3, max_seed_coverage_ratio=1.0)
    by_kind = {}
    for s in seeds:
        if s["entity_type"] == "text_alias":
            assert s["tier"] == 1 and s["id"] == f"alias_{s['entity_kind']}_{s['entity_label']}"
            by_kind.setdefault(s["entity_kind"], {})[s["entity_label"]] = s["photo_count"]
    assert by_kind == {"time": {"夏季": 3}, "location": {"火锅店": 2, "海边": 1}, "event": {"聚餐": 2}}
    assert not any(s["entity_type"] in ("ai_event", "this_photo_memory") for s in seeds)


def test_tag_seeds_skip_near_universal_tags(tagged_graph):
    seeds = select_seeds(tagged_graph, total_photos=3, max_seed_coverage_ratio=0.9)
    labels = {s["entity_label"] for s in seeds if s["entity_type"] == "text_alias"}
    assert "夏季" not in labels and "火锅店" in labels


def test_universal_tag_does_not_count_toward_cluster_pairs(tmp_path):
    conn = connect_graph_db(tmp_path / "graph.db")
    for pid in range(1, 401):
        conn.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', '{}')", (pid, pid))
        insert_alias_unit(conn, pid, "time", "夏季")
    insert_alias_unit(conn, 1, "event", "聚餐")
    insert_alias_unit(conn, 2, "event", "聚餐")
    conn.commit()
    seeds = select_seeds(conn, total_photos=400, max_seed_coverage_ratio=0.6)
    assert not [s for s in seeds if s["entity_type"] == "photo_cluster"]


def test_entity_index_uses_canonical_tags(tagged_graph):
    _, index = build_photo_entity_index(tagged_graph)
    assert index["alias_location_火锅店"]["photo_set"] == {1, 2}
    assert "alias_location_火锅馆" not in index
    assert not any(eid.startswith("ai_event_") for eid in index)
    assert index["person_a"]["photo_set"] == {1, 2}


def test_evidence_carries_environment_and_ocr(tagged_graph):
    [photo] = collect_evidence(tagged_graph, [1])
    assert photo["environment"] == "环境1" and photo["all_text"] == "招牌1"
    assert "narration" not in photo
    text = _format_photo_text([photo])
    assert "环境: 环境1" in text and "照片文字: 招牌1" in text


def test_evidence_aliases_use_canonical_tags_and_persons(tagged_graph):
    [photo] = collect_evidence(tagged_graph, [2])
    assert photo["aliases"] == {"location": ["火锅店"], "event": ["聚餐"], "time": ["夏季"], "person": ["人物#1"]}
    [photo] = collect_evidence(tagged_graph, [3])
    assert photo["aliases"] == {"location": ["海边"], "time": ["夏季"]}
