from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.plan import parse_plan, query_texts
from mgx.baseline.store import connect_baseline_db
from mgx.photo_io.manifest import run_dir

PLAN = {"main_query": "在上海喝咖啡", "fields": {"event": "喝咖啡", "location": "上海"}}


def _setup(ask_run, raw=PLAN):
    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    plan = parse_plan(raw, "q")
    return run_dir(run_id, data_root=root) / "baseline.db", plan, embed_unique(query_texts(plan))


def test_baseline_evidence_uses_only_baseline_db(ask_run):
    from mgx.ask.baseline_retrieve import baseline_evidence

    path, plan, qvec = _setup(ask_run)
    (path.parent / "graph.db").unlink()
    out = baseline_evidence(path, plan, qvec, photo_limit=1, knowledge_limit=6)
    assert [(p["photo_id"], p["expanded"]) for p in out["photos"]] == [(1, False)]
    assert out["photos"][0]["text"] == "在咖啡馆喝咖啡"
    assert out["photos"][0]["location"] == "中国上海市"
    assert out["photos"][0]["image_path"].endswith("p1.jpg")
    assert [k["id"] for k in out["knowledge"]] == ["b_omni"]
    assert set(out["domain_hits"]) == {"main", "event", "location"}


def test_location_domain_reads_address_text(ask_run):
    from mgx.ask.baseline_retrieve import baseline_domains

    path, plan, qvec = _setup(ask_run)
    hits = baseline_domains(connect_baseline_db(path), plan, qvec)["location"]
    assert set(sorted(hits, key=hits.get, reverse=True)[:2]) == {1, 4}


def test_exif_range_hits(ask_run):
    from mgx.ask.baseline_retrieve import exif_range_hits

    path, _, _ = _setup(ask_run)
    conn = connect_baseline_db(path)
    assert exif_range_hits(conn, {"start": "2024-03-01", "end": "2024-03-01"}) == {1: 1.0, 4: 1.0}
    assert exif_range_hits(conn, {"start": "2023-01-01", "end": "2023-12-31"}) == {2: 1.0, 3: 1.0}
