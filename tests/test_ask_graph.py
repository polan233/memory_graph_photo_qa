import pytest

from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.plan import parse_plan, query_texts
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir


def _setup(ask_run, raw):
    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    plan = parse_plan(raw, "q")
    return run_dir(run_id, data_root=root) / "graph.db", plan, embed_unique(query_texts(plan))


def _evidence(path, plan, qvec, photo_limit=1):
    from mgx.ask.graph_retrieve import graph_evidence

    return graph_evidence(path, plan, qvec, photo_limit=photo_limit, expand_limit=4, knowledge_limit=6)


def test_graph_evidence_selects_expands_by_address_and_finds_knowledge(ask_run):
    path, plan, qvec = _setup(ask_run, {"main_query": "在上海喝咖啡", "fields": {"event": "喝咖啡", "location": "上海"}})
    out = _evidence(path, plan, qvec)
    assert [(p["photo_id"], p["expanded"]) for p in out["photos"]] == [(1, False), (4, True)]
    assert out["photos"][1]["via"] == [{"edge": "address_edge", "from_photo_id": 1, "weight": 0.9}]
    assert out["photos"][0]["text"] == "在咖啡馆喝咖啡"
    assert out["photos"][0]["image_path"].endswith("p1.jpg")
    assert out["photos"][0]["time"] == "2024-03-01T10:00:00"
    assert [k["id"] for k in out["knowledge"]] == ["k_pat", "k_win"]
    assert set(out["domain_hits"]) == {"main", "event", "location"}


def test_time_range_limits_expansion(ask_run):
    raw = {"main_query": "喝咖啡", "time_range": {"start": "2024-03-01", "end": "2024-03-01"}}
    path, plan, qvec = _setup(ask_run, raw)
    out = _evidence(path, plan, qvec)
    assert [p["photo_id"] for p in out["photos"]] == [1, 4]
    assert out["photos"][1]["via"] == [{"edge": "time_day_edge", "from_photo_id": 1, "weight": 1.0}]

    path, plan, qvec = _setup(ask_run, {**raw, "time_range": {"start": "2024-02-01", "end": "2024-02-28"}})
    assert not [p for p in _evidence(path, plan, qvec)["photos"] if p["expanded"]]


def test_semantic_edge_threshold_is_configurable(ask_run, monkeypatch):
    path, plan, qvec = _setup(ask_run, {"main_query": "咖啡", "fields": {"environment": "室内咖啡馆"}})
    assert [p["photo_id"] for p in _evidence(path, plan, qvec)["photos"]] == [1]
    monkeypatch.setenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.4")
    out = _evidence(path, plan, qvec)
    assert [(p["photo_id"], p["via"][0]["edge"] if p["via"] else None) for p in out["photos"]] == [
        (1, None), (2, "environment_edge"),
    ]


def test_field_domains_hit_matching_photo(ask_run):
    from mgx.ask.graph_retrieve import graph_domains

    path, plan, qvec = _setup(ask_run, {"main_query": "照片", "fields": {"objects": ["杯"], "text": "星巴克", "fuzzy_time": "下午"}})
    hits = graph_domains(connect_graph_db(path), plan, qvec)
    for domain in ("objects", "text", "fuzzy_time"):
        assert max(hits[domain], key=hits[domain].get) == 1


def test_people_hits_match_face_cluster_names(tagged_graph):
    from mgx.ask.graph_retrieve import people_hits

    assert people_hits(tagged_graph, ["人物 #1"]) == {1: 1.0, 2: 1.0}
    assert people_hits(tagged_graph, ["小王"]) == {}


def test_person_edge_pairs_take_max_weight(ask_run):
    from mgx.ask.graph_retrieve import expand_by_edges

    path, _, _ = _setup(ask_run, {"main_query": "q"})
    conn = connect_graph_db(path)
    for i, w in enumerate((0.85, 0.95)):
        conn.execute("INSERT INTO person_edge (id, source_node_id, target_node_id, source_face_id, target_face_id, weight)"
                     " VALUES (?, 1, 3, ?, ?, ?)", (f"pe{i}", f"a{i}", f"b{i}", w))
    out = expand_by_edges(conn, [1], domains=["people"], exclude={1}, allowed=None, limit=4)
    assert out == [{"photo_id": 3, "matched_domains": {}, "expanded": True, "expand_score": 0.95,
                    "via": [{"edge": "person_edge", "from_photo_id": 1, "weight": 0.95}]}]


def test_location_domain_does_not_embed_again(ask_run, ask_embed):
    from mgx.ask.graph_retrieve import graph_domains

    path, plan, qvec = _setup(ask_run, {"main_query": "照片", "fields": {"location": "上海"}})
    before = len(ask_embed)
    hits = graph_domains(connect_graph_db(path), plan, qvec)
    assert len(ask_embed) == before
    assert set(hits["location"]) == {1, 4}
    assert hits["location"][1] == 1.0

    path, plan, qvec = _setup(ask_run, {"main_query": "照片", "fields": {"location": "京都"}})
    before = len(ask_embed)
    hits = graph_domains(connect_graph_db(path), plan, qvec)
    assert len(ask_embed) == before
    assert hits["location"]
