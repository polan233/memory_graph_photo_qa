import json
import time

import pytest

from mgx.graph.schema import connect_graph_db
from mgx.mining.tagging import generate_tags, split_phrases


def _graph(tmp_path, payloads):
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id, payload in payloads.items():
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (photo_id, photo_id, json.dumps(payload, ensure_ascii=False)),
        )
    conn.commit()
    return conn


def _alias_rows(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT alias_kind, text FROM context_text_units WHERE unit_type='alias' ORDER BY id"
    )]


BEACH = {"ai_time": "夏季, 白天，夏季", "ai_location": "海边", "ai_event": "游泳", "environment": "户外沙滩", "all_text": ""}


def test_generate_tags_writes_alias_units_and_caches(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    prompts = []

    def invoke(prompt):
        prompts.append(prompt)
        return {"location": ["海边", " ", "沙滩", "海边", "浴场", "码头"], "event": ["游泳"]}

    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=invoke)
    assert _alias_rows(conn) == [
        ("time", "夏季"), ("time", "白天"),
        ("location", "海边"), ("location", "沙滩"), ("location", "浴场"),
        ("event", "游泳"),
    ]
    assert stats == {"time": 2, "location": 3, "event": 1, "failed": 0}
    assert "户外沙滩" in prompts[0] and "游泳" in prompts[0]

    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: pytest.fail("cache hit expected"))
    assert stats["location"] == 3 and len(_alias_rows(conn)) == 6


def test_failed_tag_call_keeps_time_tags_and_writes_no_cache(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: None)
    assert stats == {"time": 2, "location": 0, "event": 0, "failed": 1}
    assert not (tmp_path / "tags" / "1.json").exists()


def test_tag_cache_regenerates_when_inputs_change(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    cache_dir = tmp_path / "tags"
    generate_tags(conn, cache_dir=cache_dir, invoke=lambda p: {"location": ["海边"], "event": ["游泳"]})
    generate_tags(conn, cache_dir=cache_dir, invoke=lambda p: pytest.fail("cache hit expected"))

    conn.execute(
        "UPDATE nodes SET payload_json=? WHERE id=1",
        (json.dumps({**BEACH, "environment": "室内泳池"}, ensure_ascii=False),),
    )
    calls = []

    def invoke(prompt):
        calls.append(prompt)
        return {"location": ["泳池"], "event": ["游泳"]}

    generate_tags(conn, cache_dir=cache_dir, invoke=invoke)
    assert len(calls) == 1 and "室内泳池" in calls[0]
    assert ("location", "泳池") in _alias_rows(conn)
    cached = json.loads((cache_dir / "1.json").read_text(encoding="utf-8"))
    assert cached["location"] == ["泳池"] and cached["inputs"]["environment"] == "室内泳池"


def test_keyless_tag_reply_counts_as_failure(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: {"locations": ["海边"]})
    assert stats["failed"] == 1
    assert not (tmp_path / "tags" / "1.json").exists()


def test_reply_missing_one_tag_key_counts_as_failure(tmp_path):
    conn = _graph(tmp_path, {1: BEACH})
    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: {"location": ["海边"]})
    assert stats["failed"] == 1 and stats["location"] == 0
    assert not (tmp_path / "tags" / "1.json").exists()


def test_empty_inputs_skip_model_call(tmp_path):
    conn = _graph(tmp_path, {1: {"ai_time": ""}})
    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=lambda p: pytest.fail("no call expected"))
    assert stats == {"time": 0, "location": 0, "event": 0, "failed": 0}


def test_rows_follow_photo_order_when_calls_finish_out_of_order(tmp_path, monkeypatch):
    monkeypatch.delenv("MGX_CONCURRENCY", raising=False)
    conn = _graph(tmp_path, {i: {**BEACH, "ai_time": "", "ai_event": f"事件{i}"} for i in (1, 2, 3)})

    def invoke(prompt):
        i = next(i for i in (1, 2, 3) if f"事件{i}" in prompt)
        time.sleep(0.1 * (3 - i))
        return None if i == 2 else {"location": [f"地点{i}"], "event": []}

    stats = generate_tags(conn, cache_dir=tmp_path / "tags", invoke=invoke)
    assert _alias_rows(conn) == [("location", "地点1"), ("location", "地点3")]
    assert stats == {"time": 0, "location": 2, "event": 0, "failed": 1}


def test_split_phrases():
    assert split_phrases("夏季，白天、夜晚; 冬, 夏季") == ["夏季", "白天", "夜晚", "冬"]
    assert split_phrases(None) == []
