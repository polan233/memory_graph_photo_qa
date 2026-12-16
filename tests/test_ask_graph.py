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
    assert [(p["photo_id"], p["expanded"]) for p in out["photos"]] == [(1, False), (4, False)]
    assert out["photos"][1]["via"] == []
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
    assert all(not photo["expanded"] and photo["via"] == [] for photo in out["photos"])

    path, plan, qvec = _setup(ask_run, {**raw, "time_range": {"start": "2024-02-01", "end": "2024-02-28"}})
    assert not [p for p in _evidence(path, plan, qvec)["photos"] if p["expanded"]]


def test_semantic_edge_threshold_is_configurable(ask_run, monkeypatch):
    from mgx.ask.graph_retrieve import expand_by_edges

    path, _, _ = _setup(ask_run, {"main_query": "咖啡"})
    conn = connect_graph_db(path)
    assert expand_by_edges(conn, [1], domains=["environment"], exclude=set(), allowed={2}, limit=4) == []
    monkeypatch.setenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.4")
    out = expand_by_edges(conn, [1], domains=["environment"], exclude=set(), allowed={2}, limit=4)
    assert [(p["photo_id"], p["via"][0]["edge"]) for p in out] == [(2, "environment_edge")]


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


def test_expanded_photos_mark_pool_membership_and_domain_scores(ask_run, monkeypatch):
    from mgx.ask import graph_retrieve

    hits = {
        "main": {1: 0.9},
        "location": {1: 1.0, 4: 1.0, 3: 0.5},
        "event": {4: 0.8, 3: 0.7},
        "objects": {3: 0.4},
    }
    monkeypatch.setattr(graph_retrieve, "graph_domains", lambda conn, plan, qvec: hits)
    path, plan, qvec = _setup(ask_run, {"main_query": "咖啡"})
    out = graph_retrieve.graph_evidence(
        path, plan, qvec, photo_limit=2, expand_limit=4, knowledge_limit=1, knowledge_min_score=0.0
    )
    photos = out["photos"]
    assert [(p["photo_id"], p["expanded"], p["in_pool"]) for p in photos] == [
        (1, False, True),
        (4, False, True),
        (3, False, True),
    ]
    by_id = {p["photo_id"]: p for p in photos}
    assert by_id[3]["matched_domains"] == {"location": 0.5, "event": 0.7, "objects": 0.4}
    assert by_id[4]["matched_domains"] == {"location": 1.0, "event": 0.8}
    assert by_id[1]["matched_domains"]["main"] == 0.9
    assert all(photo["via"] == [] for photo in photos)


def test_log_record_keeps_photo_id_and_expanded_only():
    from mgx.ask.log import log_record

    result = {
        "query_id": "q",
        "created_at": "t",
        "question": "q",
        "plan": {},
        "plan_ms": 1,
        "panels": [{
            "slot": "left",
            "method": "graph",
            "photos": [{
                "photo_id": 4,
                "expanded": True,
                "in_pool": False,
                "matched_domains": {"location": 1.0},
                "via": [{"edge": "address_edge", "from_photo_id": 1, "weight": 0.9}],
            }],
            "knowledge": [],
            "answer": "",
            "cited_photo_ids": [],
            "cited_knowledge_ids": [],
            "domain_hits": {"main": 1},
            "timings": {},
            "error": None,
        }],
    }
    logged = log_record(result)["panels"]["graph"]["photos"]
    assert logged == [{"photo_id": 4, "expanded": True}]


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


def test_expansion_satisfies_location_as_well_as_time(ask_run, monkeypatch):
    from mgx.ask import graph_retrieve

    hits = {
        "main": {1: 0.9, 2: 0.8},
        "location": {1: 1.0},
        "time_range": {1: 1.0, 2: 1.0},
        "environment": {1: 0.9, 2: 0.8},
    }
    monkeypatch.setattr(graph_retrieve, "graph_domains", lambda conn, plan, qvec: hits)
    monkeypatch.setenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.4")
    path, plan, qvec = _setup(ask_run, {
        "main_query": "照片", "time_range": {"start": "2023-01-01", "end": "2024-03-01"},
    })
    out = graph_retrieve.graph_evidence(path, plan, qvec, photo_limit=8, expand_limit=4, knowledge_limit=1)
    assert [photo["photo_id"] for photo in out["photos"]] == [1]


def test_all_complete_candidates_are_marked_in_pool(ask_run, monkeypatch):
    from mgx.ask import graph_retrieve

    hits = {"main": {1: 0.9}, "event": {3: 0.8}}
    monkeypatch.setattr(graph_retrieve, "graph_domains", lambda conn, plan, qvec: hits)
    path, plan, qvec = _setup(ask_run, {"main_query": "照片"})
    out = graph_retrieve.graph_evidence(path, plan, qvec, photo_limit=1, expand_limit=0, knowledge_limit=1)
    assert {photo["photo_id"] for photo in out["photos"]} == {1, 3}
    assert all(photo["in_pool"] for photo in out["photos"])


def test_graph_expansion_preserves_legacy_seed_coverage(ask_run, monkeypatch):
    from mgx.ask import graph_retrieve

    hits = {
        "main": {pid: 1.0 - pid / 10 for pid in range(1, 7)},
        "event": {7: 0.9, 8: 0.8},
    }
    monkeypatch.setattr(graph_retrieve, "graph_domains", lambda conn, plan, qvec: hits)
    calls = []

    def fake_expand(conn, seeds, **kwargs):
        calls.append(list(seeds))
        pid = 91 if seeds == [7, 8, 1, 2, 3] else 90
        return [{"photo_id": pid, "matched_domains": {}, "expanded": True, "via": []}]

    monkeypatch.setattr(graph_retrieve, "expand_by_edges", fake_expand)
    path, plan, qvec = _setup(ask_run, {"main_query": "照片"})
    out = graph_retrieve.graph_evidence(path, plan, qvec, photo_limit=8, expand_limit=4, knowledge_limit=1)
    assert calls == [[7, 8, 1, 2, 3], [1, 2, 3, 4, 5]]
    assert {90, 91} <= {photo["photo_id"] for photo in out["photos"]}
